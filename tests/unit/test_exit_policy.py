"""Unit tests for the pure ExitPolicy domain service."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.domain.entities.position import NeutralPosition
from app.domain.services.exit_policy import ExitPolicy
from app.domain.value_objects.market import ExchangePosition, FundingInfo

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)


def make_position(notional: str = "400") -> NeutralPosition:
    return NeutralPosition(
        symbol="BTC",
        long_venue="hyperliquid",
        short_venue="binance",
        notional_usd=Decimal(notional),
        entry_long_rate=Decimal("-0.0001"),
        entry_short_rate=Decimal("0.0003"),
        entry_apy=Decimal("250"),
        created_at=NOW,
    )


def funding(venue: str, rate: str, interval: str = "8") -> FundingInfo:
    return FundingInfo(
        venue=venue,
        symbol="BTC/USDT:USDT",
        rate=Decimal(rate),
        interval_hours=Decimal(interval),
        mark_price=Decimal("50000"),
    )


def leg(venue: str, side: str, upnl: str) -> ExchangePosition:
    return ExchangePosition(
        venue=venue,
        symbol="BTC/USDT:USDT",
        side=side,
        amount=Decimal("0.008"),
        entry_price=Decimal("50000"),
        mark_price=Decimal("50000"),
        unrealized_pnl_usd=Decimal(upnl),
    )


def make_policy(min_funding: str = "5", stop_loss: str = "50") -> ExitPolicy:
    return ExitPolicy(
        exit_min_funding_bps=Decimal(min_funding),
        stop_loss_bps=Decimal(stop_loss),
    )


class TestExitPolicy:
    def test_healthy_position_stays_open(self) -> None:
        # short pays 0.0003/8h = 9 bps/day, long pays -0.0001/8h = -3 bps/day
        # net edge = 9 - (-3) = 12 bps/day > 5 floor
        decision = make_policy().evaluate(
            make_position(),
            funding("hyperliquid", "-0.0001"),
            funding("binance", "0.0003"),
            leg("hyperliquid", "long", "1"),
            leg("binance", "short", "-1"),
        )
        assert not decision.should_close
        assert decision.net_funding_bps_per_day == Decimal("12.0")

    def test_funding_compression_triggers_close(self) -> None:
        # net edge = 3 - 0 = 3 bps/day <= 5 floor
        decision = make_policy().evaluate(
            make_position(),
            funding("hyperliquid", "0"),
            funding("binance", "0.0001"),
            leg("hyperliquid", "long", "0"),
            leg("binance", "short", "0"),
        )
        assert decision.should_close
        assert decision.reason == "funding_compressed"

    def test_funding_flip_triggers_close(self) -> None:
        # short venue now negative: net edge = -3 - 3 = -6 bps/day
        decision = make_policy().evaluate(
            make_position(),
            funding("hyperliquid", "0.0001"),
            funding("binance", "-0.0001"),
            leg("hyperliquid", "long", "0"),
            leg("binance", "short", "0"),
        )
        assert decision.should_close
        assert decision.reason == "funding_compressed"
        assert decision.net_funding_bps_per_day == Decimal("-6.0")

    def test_stop_loss_triggers_close(self) -> None:
        # 50 bps of 400 notional = $2 loss threshold
        decision = make_policy().evaluate(
            make_position("400"),
            funding("hyperliquid", "-0.0001"),
            funding("binance", "0.0003"),
            leg("hyperliquid", "long", "-1.5"),
            leg("binance", "short", "-0.5"),
        )
        assert decision.should_close
        assert decision.reason == "stop_loss"
        assert decision.unrealized_pnl_usd == Decimal("-2.0")

    def test_stop_loss_takes_priority_over_funding(self) -> None:
        decision = make_policy().evaluate(
            make_position("400"),
            funding("hyperliquid", "0"),
            funding("binance", "0"),
            leg("hyperliquid", "long", "-5"),
            leg("binance", "short", "0"),
        )
        assert decision.should_close
        assert decision.reason == "stop_loss"

    def test_missing_legs_still_evaluates_funding(self) -> None:
        decision = make_policy().evaluate(
            make_position(),
            funding("hyperliquid", "0"),
            funding("binance", "0.0001"),
            None,
            None,
        )
        assert decision.should_close
        assert decision.reason == "funding_compressed"
        assert decision.unrealized_pnl_usd == Decimal("0")

    def test_mixed_funding_intervals_normalized(self) -> None:
        # 1h venue: 0.0001*24 = 24 bps/day vs 8h venue: 0.0001*3 = 3 bps/day
        decision = make_policy().evaluate(
            make_position(),
            funding("binance", "0.0001", interval="8"),
            funding("hyperliquid", "0.0001", interval="1"),
            None,
            None,
        )
        assert not decision.should_close
        assert decision.net_funding_bps_per_day == Decimal("21.0")

    def test_invalid_stop_loss_config(self) -> None:
        with pytest.raises(ValueError, match="stop_loss_bps"):
            make_policy(stop_loss="0")
