"""Unit tests for ManagePositionsUseCase (exit execution + external changes)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.application.use_cases.manage_positions import ManagePositionsUseCase
from app.domain.entities.order import OrderFill, OrderSide
from app.domain.entities.position import NeutralPosition
from app.domain.services.exit_policy import ExitPolicy
from app.domain.value_objects.market import ExchangePosition
from app.domain.value_objects.position_status import PositionStatus
from tests.fixtures.trading import (
    FakeTradingExchange,
    InMemoryPositionRepository,
    RecordingNotifier,
)

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
LONG_SYMBOL = "BTC/USDC:USDC"
SHORT_SYMBOL = "BTC/USDT:USDT"


def make_fill(venue: str, symbol: str, side: OrderSide) -> OrderFill:
    return OrderFill(
        order_id=f"o-{venue}",
        venue=venue,
        symbol=symbol,
        side=side,
        amount=Decimal("0.008"),
        price=Decimal("50000"),
        fee_usd=Decimal("0"),
        filled_at=NOW,
    )


def make_open_position() -> NeutralPosition:
    return NeutralPosition(
        symbol="BTC",
        long_venue="hyperliquid",
        short_venue="binance",
        notional_usd=Decimal("400"),
        entry_long_rate=Decimal("-0.0001"),
        entry_short_rate=Decimal("0.0003"),
        entry_apy=Decimal("250"),
        created_at=NOW,
    ).opened(
        make_fill("hyperliquid", LONG_SYMBOL, OrderSide.BUY),
        make_fill("binance", SHORT_SYMBOL, OrderSide.SELL),
        NOW,
    )


def live_leg(venue: str, symbol: str, side: str, upnl: str = "0") -> ExchangePosition:
    return ExchangePosition(
        venue=venue,
        symbol=symbol,
        side=side,
        amount=Decimal("0.008"),
        entry_price=Decimal("50000"),
        mark_price=Decimal("50000"),
        unrealized_pnl_usd=Decimal(upnl),
    )


class Harness:
    def __init__(self) -> None:
        self.call_log: list[tuple[str, str]] = []
        self.hyperliquid = FakeTradingExchange(
            "hyperliquid", funding_rate="-0.0001", call_log=self.call_log
        )
        self.binance = FakeTradingExchange(
            "binance", funding_rate="0.0003", call_log=self.call_log
        )
        self.hyperliquid.live_position = live_leg("hyperliquid", LONG_SYMBOL, "long")
        self.binance.live_position = live_leg("binance", SHORT_SYMBOL, "short")
        self.repository = InMemoryPositionRepository()
        self.notifier = RecordingNotifier()
        self.use_case = ManagePositionsUseCase(
            exchanges={"hyperliquid": self.hyperliquid, "binance": self.binance},
            repository=self.repository,
            exit_policy=ExitPolicy(
                exit_min_funding_bps=Decimal("5"), stop_loss_bps=Decimal("50")
            ),
            notifier=self.notifier,
        )

    async def seed_open_position(self) -> NeutralPosition:
        position = make_open_position()
        await self.repository.save(position)
        return position


@pytest.fixture
def harness() -> Harness:
    return Harness()


class TestExitExecution:
    async def test_healthy_position_stays_open(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.OPEN
        assert harness.hyperliquid.closes == []

    async def test_funding_compression_closes_position(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        harness.binance.funding_rate = Decimal("0")  # edge gone
        harness.hyperliquid.funding_rate = Decimal("0")
        await harness.use_case.execute()

        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.CLOSED
        assert loaded.close_reason == "funding_compressed"
        assert len(harness.binance.closes) == 1
        assert len(harness.hyperliquid.closes) == 1
        assert any("Closed" in m for m in harness.notifier.html_messages)

    async def test_close_order_reverse_of_open(self, harness: Harness) -> None:
        await harness.seed_open_position()
        harness.binance.funding_rate = Decimal("0")
        harness.hyperliquid.funding_rate = Decimal("0")
        await harness.use_case.execute()
        close_venues = [v for v, action in harness.call_log if action == "close"]
        assert close_venues == ["binance", "hyperliquid"]  # liquid leg first

    async def test_stop_loss_closes_position(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        # combined -$3 < -$2 (50 bps of 400)
        harness.hyperliquid.live_position = live_leg(
            "hyperliquid", LONG_SYMBOL, "long", upnl="-2.5"
        )
        harness.binance.live_position = live_leg(
            "binance", SHORT_SYMBOL, "short", upnl="-0.5"
        )
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.CLOSED
        assert loaded.close_reason == "stop_loss"

    async def test_realized_pnl_recorded(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        harness.binance.funding_rate = Decimal("0")
        harness.hyperliquid.funding_rate = Decimal("0")
        harness.hyperliquid.price = Decimal("50100")  # long leg +0.8
        harness.binance.price = Decimal("49900")  # short leg +0.8
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.realized_pnl_usd == Decimal("1.6")


class TestCloseFailures:
    async def test_first_close_failure_reverts_to_open(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        harness.binance.funding_rate = Decimal("0")
        harness.hyperliquid.funding_rate = Decimal("0")
        harness.binance.fail_close = True  # first leg to close fails
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.OPEN  # retry next cycle

    async def test_partial_close_stays_closing_and_alerts(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        harness.binance.funding_rate = Decimal("0")
        harness.hyperliquid.funding_rate = Decimal("0")
        harness.hyperliquid.fail_close = True  # second leg fails
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.CLOSING
        assert any("PARTIAL CLOSE" in m for m in harness.notifier.html_messages)


class TestExternalChanges:
    async def test_both_legs_gone_marked_closed(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        harness.hyperliquid.live_position = None
        harness.binance.live_position = None
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.CLOSED
        assert loaded.close_reason == "closed_externally"

    async def test_one_leg_gone_survivor_emergency_closed(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        harness.hyperliquid.live_position = None  # long leg liquidated
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.CLOSED
        assert loaded.close_reason == "leg_lost_emergency_close"
        assert harness.binance.closes == [(SHORT_SYMBOL, "short", Decimal("0.008"))]

    async def test_survivor_close_failure_alerts_and_stays_open(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        harness.hyperliquid.live_position = None
        harness.binance.fail_close = True
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.OPEN  # retried next cycle
        assert any("Close manually NOW" in m for m in harness.notifier.html_messages)

    async def test_venue_error_leaves_position_untouched(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        harness.hyperliquid.fail_market_data = True
        await harness.use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.OPEN


class TestManualClose:
    async def test_close_by_id(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        result = await harness.use_case.close_position(position.position_id, "manual")
        assert result is not None
        assert result.status is PositionStatus.CLOSED
        assert result.close_reason == "manual"

    async def test_close_unknown_id_returns_none(self, harness: Harness) -> None:
        assert await harness.use_case.close_position("nope", "manual") is None

    async def test_close_terminal_position_returns_none(self, harness: Harness) -> None:
        position = await harness.seed_open_position()
        await harness.use_case.close_position(position.position_id, "manual")
        assert await harness.use_case.close_position(position.position_id, "manual") is None
