"""Unit tests for the pure ExecutionPolicy domain service."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.entities.position import NeutralPosition
from app.domain.services.execution_policy import ExecutionPolicy
from app.domain.value_objects.position_status import PositionStatus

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
        oi_rank=5,
        detected_at=NOW,
        last_seen_at=NOW,
    )
    defaults.update(kwargs)
    return FundingOpportunity(**defaults)  # type: ignore[arg-type]


def make_position(symbol: str = "ETH", status: PositionStatus = PositionStatus.OPENING) -> NeutralPosition:
    return NeutralPosition(
        symbol=symbol,
        long_venue="hyperliquid",
        short_venue="binance",
        notional_usd=Decimal("400"),
        entry_long_rate=Decimal("0"),
        entry_short_rate=Decimal("0.0003"),
        entry_apy=Decimal("200"),
        status=status,
        created_at=NOW,
    )


def make_policy(**kwargs: object) -> ExecutionPolicy:
    defaults = dict(
        tradeable_exchanges=frozenset({"binance", "bybit", "okx", "hyperliquid"}),
        min_apy=Decimal("150"),
        capital_per_position_usd=Decimal("200"),
        max_concurrent_positions=3,
        max_total_notional_usd=Decimal("2000"),
        max_oi_rank=0,
    )
    defaults.update(kwargs)
    return ExecutionPolicy(**defaults)  # type: ignore[arg-type]


class TestExecutionPolicy:
    def test_qualifies_clean_opportunity(self) -> None:
        decision = make_policy().qualify(make_opportunity(), [])
        assert decision.ok

    def test_empty_allowlist_blocks_everything(self) -> None:
        decision = make_policy(tradeable_exchanges=frozenset()).qualify(make_opportunity(), [])
        assert not decision.ok
        assert decision.reason == "no tradeable venues configured"

    def test_venue_not_allowlisted(self) -> None:
        decision = make_policy().qualify(
            make_opportunity(short_exchange="dydx"), []
        )
        assert not decision.ok
        assert decision.reason == "venue not in tradeable allowlist"

    def test_allowlist_is_case_insensitive(self) -> None:
        policy = make_policy(tradeable_exchanges=frozenset({"Binance", "HyperLiquid"}))
        assert policy.qualify(make_opportunity(), []).ok

    def test_apy_below_floor(self) -> None:
        decision = make_policy().qualify(make_opportunity(apy=Decimal("100")), [])
        assert not decision.ok
        assert decision.reason == "apy below execution floor"

    def test_oi_rank_filter(self) -> None:
        policy = make_policy(max_oi_rank=10)
        assert policy.qualify(make_opportunity(oi_rank=5), []).ok
        assert not policy.qualify(make_opportunity(oi_rank=50), []).ok
        assert not policy.qualify(make_opportunity(oi_rank=None), []).ok

    def test_symbol_already_held(self) -> None:
        decision = make_policy().qualify(
            make_opportunity(symbol="btc"), [make_position("BTC")]
        )
        assert not decision.ok
        assert decision.reason == "symbol already held"

    def test_terminal_position_does_not_block_symbol(self) -> None:
        closed = make_position("BTC", PositionStatus.OPENING).failed("x", NOW)
        decision = make_policy().qualify(make_opportunity(), [closed])
        assert decision.ok

    def test_max_concurrent_reached(self) -> None:
        positions = [make_position(s) for s in ("ETH", "SOL", "DOGE")]
        decision = make_policy(max_concurrent_positions=3).qualify(
            make_opportunity(), positions
        )
        assert not decision.ok
        assert decision.reason == "max concurrent positions reached"

    def test_total_notional_cap_reached(self) -> None:
        # two active positions deploy 2 * 400 * 2 = 1600; new one needs 400 more
        positions = [make_position("ETH"), make_position("SOL")]
        decision = make_policy(max_total_notional_usd=Decimal("1900")).qualify(
            make_opportunity(), positions
        )
        assert not decision.ok
        assert decision.reason == "total notional cap reached"

    def test_deployed_notional_counts_active_only(self) -> None:
        active = make_position("ETH")
        terminal = make_position("SOL").failed("x", NOW)
        total = ExecutionPolicy.deployed_notional([active, terminal])
        assert total == Decimal("800")
