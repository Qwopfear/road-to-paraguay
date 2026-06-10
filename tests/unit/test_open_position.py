"""Unit tests for OpenPositionUseCase — the leg-risk core."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.application.use_cases.open_position import OpenPositionUseCase
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.services.execution_policy import ExecutionPolicy
from app.domain.services.position_sizer import PositionSizer
from app.domain.value_objects.position_status import PositionStatus
from tests.fixtures.trading import (
    FakeTradingExchange,
    InMemoryPositionRepository,
    RecordingNotifier,
)

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)


def make_opportunity(**kwargs: object) -> FundingOpportunity:
    defaults = dict(
        symbol="BTC",
        long_exchange="hyperliquid",
        short_exchange="binance",
        long_rate=Decimal("-0.0001"),
        short_rate=Decimal("0.0003"),
        spread_bps=Decimal("50"),
        apy=Decimal("250"),
        detected_at=NOW,
        last_seen_at=NOW,
    )
    defaults.update(kwargs)
    return FundingOpportunity(**defaults)  # type: ignore[arg-type]


class Harness:
    def __init__(self) -> None:
        self.call_log: list[tuple[str, str]] = []
        self.hyperliquid = FakeTradingExchange(
            "hyperliquid", funding_rate="-0.0001", call_log=self.call_log
        )
        self.binance = FakeTradingExchange(
            "binance", funding_rate="0.0003", call_log=self.call_log
        )
        self.repository = InMemoryPositionRepository()
        self.notifier = RecordingNotifier()
        self.use_case = OpenPositionUseCase(
            exchanges={"hyperliquid": self.hyperliquid, "binance": self.binance},
            repository=self.repository,
            sizer=PositionSizer(
                capital_per_position_usd=Decimal("200"),
                leverage=Decimal("2"),
                per_venue_max_notional_usd=Decimal("500"),
                max_total_notional_usd=Decimal("1000"),
            ),
            policy=ExecutionPolicy(
                tradeable_exchanges=frozenset({"binance", "hyperliquid"}),
                min_apy=Decimal("150"),
                capital_per_position_usd=Decimal("200"),
                max_concurrent_positions=3,
                max_total_notional_usd=Decimal("1000"),
            ),
            notifier=self.notifier,
            min_entry_net_funding_bps=Decimal("5"),
        )


@pytest.fixture
def harness() -> Harness:
    return Harness()


class TestHappyPath:
    async def test_opens_position(self, harness: Harness) -> None:
        opened = await harness.use_case.execute([make_opportunity()])
        assert len(opened) == 1
        position = opened[0]
        assert position.status is PositionStatus.OPEN
        assert position.long_fill is not None
        assert position.short_fill is not None
        assert position.long_fill.venue == "hyperliquid"
        assert position.short_fill.venue == "binance"
        # 200 * 2x leverage / 50000 = 0.008
        assert position.long_fill.amount == Decimal("0.008")
        assert (await harness.repository.get(position.position_id)) == position
        assert any("Opened" in m for m in harness.notifier.html_messages)

    async def test_less_liquid_leg_placed_first(self, harness: Harness) -> None:
        await harness.use_case.execute([make_opportunity()])
        order_venues = [venue for venue, action in harness.call_log if "order" in action]
        assert order_venues == ["hyperliquid", "binance"]

    async def test_short_leg_first_when_short_venue_less_liquid(self, harness: Harness) -> None:
        harness.binance.funding_rate = Decimal("-0.0001")
        harness.hyperliquid.funding_rate = Decimal("0.0003")
        await harness.use_case.execute(
            [make_opportunity(long_exchange="binance", short_exchange="hyperliquid")]
        )
        first_venue, first_action = harness.call_log[0]
        assert first_venue == "hyperliquid"
        assert first_action == "order:sell"


class TestRollback:
    async def test_leg_b_failure_rolls_back_leg_a(self, harness: Harness) -> None:
        harness.binance.fail_orders = True  # leg B (liquid venue) fails
        harness.hyperliquid.price = Decimal("50000")
        opened = await harness.use_case.execute([make_opportunity()])
        assert opened == []

        positions = await harness.repository.get_all()
        assert len(positions) == 1
        position = positions[0]
        assert position.status is PositionStatus.ROLLED_BACK
        assert "leg B failed" in (position.close_reason or "")
        # leg A was emergency-closed on hyperliquid
        assert harness.hyperliquid.closes == [("BTC/USDC:USDC", "long", Decimal("0.008"))]
        assert any("Rolled back" in m for m in harness.notifier.html_messages)

    async def test_rollback_close_failure_keeps_position_active(self, harness: Harness) -> None:
        harness.binance.fail_orders = True
        harness.hyperliquid.fail_close = True
        await harness.use_case.execute([make_opportunity()])

        positions = await harness.repository.get_all()
        assert positions[0].status is PositionStatus.OPENING  # still active for reconcile
        assert positions[0].is_active
        assert any("ROLLBACK FAILED" in m for m in harness.notifier.html_messages)

    async def test_leg_a_failure_marks_failed_no_exposure(self, harness: Harness) -> None:
        harness.hyperliquid.fail_orders = True  # leg A fails
        await harness.use_case.execute([make_opportunity()])

        positions = await harness.repository.get_all()
        assert positions[0].status is PositionStatus.FAILED
        assert harness.binance.orders == []  # leg B never attempted
        assert harness.binance.closes == []
        assert any("Entry failed" in m for m in harness.notifier.html_messages)


class TestGuards:
    async def test_unqualified_opportunity_skipped(self, harness: Harness) -> None:
        opened = await harness.use_case.execute([make_opportunity(apy=Decimal("10"))])
        assert opened == []
        assert await harness.repository.get_all() == []
        assert harness.call_log == []

    async def test_live_edge_gone_skips_without_intent(self, harness: Harness) -> None:
        # Loris claimed 250% APY but venues show flat funding.
        harness.binance.funding_rate = Decimal("0.00001")
        harness.hyperliquid.funding_rate = Decimal("0")
        opened = await harness.use_case.execute([make_opportunity()])
        assert opened == []
        assert await harness.repository.get_all() == []

    async def test_market_data_failure_skips(self, harness: Harness) -> None:
        harness.binance.fail_market_data = True
        opened = await harness.use_case.execute([make_opportunity()])
        assert opened == []
        assert await harness.repository.get_all() == []

    async def test_missing_venue_skipped(self, harness: Harness) -> None:
        opened = await harness.use_case.execute(
            [make_opportunity(short_exchange="okx")]
        )
        assert opened == []

    async def test_symbol_already_held_not_reopened(self, harness: Harness) -> None:
        first = await harness.use_case.execute([make_opportunity()])
        assert len(first) == 1
        second = await harness.use_case.execute([make_opportunity()])
        assert second == []
        assert len(await harness.repository.get_all()) == 1

    async def test_multiple_opportunities_respect_caps(self, harness: Harness) -> None:
        # total cap 1000 → first (800 deployed) fits, second (another 800) doesn't.
        opened = await harness.use_case.execute(
            [make_opportunity(), make_opportunity(symbol="ETH")]
        )
        assert len(opened) == 1
