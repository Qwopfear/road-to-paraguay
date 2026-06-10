"""Unit tests for ReconcilePositionsUseCase (crash/restart state repair)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.application.use_cases.reconcile_positions import ReconcilePositionsUseCase
from app.domain.entities.order import OrderFill, OrderSide
from app.domain.entities.position import NeutralPosition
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


def make_position(status: PositionStatus = PositionStatus.OPENING) -> NeutralPosition:
    position = NeutralPosition(
        symbol="BTC",
        long_venue="hyperliquid",
        short_venue="binance",
        notional_usd=Decimal("400"),
        entry_long_rate=Decimal("-0.0001"),
        entry_short_rate=Decimal("0.0003"),
        entry_apy=Decimal("250"),
        created_at=NOW,
    )
    if status in (PositionStatus.OPEN, PositionStatus.CLOSING):
        position = position.opened(
            make_fill("hyperliquid", LONG_SYMBOL, OrderSide.BUY),
            make_fill("binance", SHORT_SYMBOL, OrderSide.SELL),
            NOW,
        )
    if status is PositionStatus.CLOSING:
        position = position.closing()
    return position


def live_leg(venue: str, symbol: str, side: str) -> ExchangePosition:
    return ExchangePosition(
        venue=venue,
        symbol=symbol,
        side=side,
        amount=Decimal("0.008"),
        entry_price=Decimal("50001"),
        mark_price=Decimal("50001"),
        unrealized_pnl_usd=Decimal("0"),
    )


class Harness:
    def __init__(self) -> None:
        self.hyperliquid = FakeTradingExchange("hyperliquid")
        self.binance = FakeTradingExchange("binance")
        self.repository = InMemoryPositionRepository()
        self.notifier = RecordingNotifier()
        self.use_case = ReconcilePositionsUseCase(
            exchanges={"hyperliquid": self.hyperliquid, "binance": self.binance},
            repository=self.repository,
            notifier=self.notifier,
        )

    def legs(self, long_present: bool, short_present: bool) -> None:
        self.hyperliquid.live_position = (
            live_leg("hyperliquid", LONG_SYMBOL, "long") if long_present else None
        )
        self.binance.live_position = (
            live_leg("binance", SHORT_SYMBOL, "short") if short_present else None
        )

    async def run(self, position: NeutralPosition) -> NeutralPosition:
        await self.repository.save(position)
        await self.use_case.execute()
        loaded = await self.repository.get(position.position_id)
        assert loaded is not None
        return loaded


@pytest.fixture
def harness() -> Harness:
    return Harness()


class TestReconcileOpening:
    async def test_no_legs_marks_failed(self, harness: Harness) -> None:
        harness.legs(False, False)
        result = await harness.run(make_position(PositionStatus.OPENING))
        assert result.status is PositionStatus.FAILED

    async def test_both_legs_recovers_open(self, harness: Harness) -> None:
        harness.legs(True, True)
        result = await harness.run(make_position(PositionStatus.OPENING))
        assert result.status is PositionStatus.OPEN
        assert result.long_fill is not None
        assert result.long_fill.order_id.startswith("reconciled-")
        assert result.long_fill.price == Decimal("50001")
        assert any("recovered as OPEN" in m for m in harness.notifier.html_messages)

    async def test_naked_leg_closed_and_rolled_back(self, harness: Harness) -> None:
        harness.legs(True, False)
        result = await harness.run(make_position(PositionStatus.OPENING))
        assert result.status is PositionStatus.ROLLED_BACK
        assert harness.hyperliquid.closes == [(LONG_SYMBOL, "long", Decimal("0.008"))]

    async def test_naked_leg_close_failure_stays_opening(self, harness: Harness) -> None:
        harness.legs(False, True)
        harness.binance.fail_close = True
        result = await harness.run(make_position(PositionStatus.OPENING))
        assert result.status is PositionStatus.OPENING  # stays active for retry
        assert any("ROLLBACK FAILED" in m for m in harness.notifier.html_messages)


class TestReconcileOpen:
    async def test_matching_state_untouched(self, harness: Harness) -> None:
        harness.legs(True, True)
        position = make_position(PositionStatus.OPEN)
        result = await harness.run(position)
        assert result == position

    async def test_both_legs_gone_marks_closed(self, harness: Harness) -> None:
        harness.legs(False, False)
        result = await harness.run(make_position(PositionStatus.OPEN))
        assert result.status is PositionStatus.CLOSED
        assert result.close_reason == "closed_externally"

    async def test_naked_leg_closed(self, harness: Harness) -> None:
        harness.legs(False, True)
        result = await harness.run(make_position(PositionStatus.OPEN))
        assert result.status is PositionStatus.CLOSED
        assert "naked binance leg closed" in (result.close_reason or "")
        assert harness.binance.closes == [(SHORT_SYMBOL, "short", Decimal("0.008"))]


class TestReconcileClosing:
    async def test_close_completed_marks_closed(self, harness: Harness) -> None:
        harness.legs(False, False)
        result = await harness.run(make_position(PositionStatus.CLOSING))
        assert result.status is PositionStatus.CLOSED

    async def test_both_legs_still_live_reverts_to_open(self, harness: Harness) -> None:
        harness.legs(True, True)
        result = await harness.run(make_position(PositionStatus.CLOSING))
        assert result.status is PositionStatus.OPEN

    async def test_partial_close_finishes_remaining_leg(self, harness: Harness) -> None:
        harness.legs(True, False)
        result = await harness.run(make_position(PositionStatus.CLOSING))
        assert result.status is PositionStatus.CLOSED
        assert harness.hyperliquid.closes == [(LONG_SYMBOL, "long", Decimal("0.008"))]


class TestReconcileRobustness:
    async def test_venue_error_leaves_position_untouched(self, harness: Harness) -> None:
        harness.legs(True, True)
        harness.hyperliquid.fail_market_data = True
        position = make_position(PositionStatus.OPEN)
        result = await harness.run(position)
        assert result == position

    async def test_terminal_positions_ignored(self, harness: Harness) -> None:
        harness.legs(True, True)
        position = make_position(PositionStatus.OPENING).failed("x", NOW)
        result = await harness.run(position)
        assert result.status is PositionStatus.FAILED

    async def test_missing_venue_skipped(self, harness: Harness) -> None:
        use_case = ReconcilePositionsUseCase(
            exchanges={}, repository=harness.repository, notifier=harness.notifier
        )
        position = make_position(PositionStatus.OPEN)
        await harness.repository.save(position)
        await use_case.execute()
        loaded = await harness.repository.get(position.position_id)
        assert loaded == position
