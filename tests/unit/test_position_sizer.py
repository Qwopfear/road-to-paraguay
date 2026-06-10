"""Unit tests for the pure PositionSizer domain service."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.services.position_sizer import PositionSizer
from app.domain.value_objects.market import MarketInfo


def make_market(
    venue: str = "binance",
    price: str = "50000",
    min_notional: str = "10",
    min_amount: str = "0",
    step: str = "0.001",
    max_leverage: str = "20",
) -> MarketInfo:
    return MarketInfo(
        venue=venue,
        symbol="BTC/USDT:USDT",
        price=Decimal(price),
        min_notional_usd=Decimal(min_notional),
        min_amount=Decimal(min_amount),
        amount_step=Decimal(step),
        max_leverage=Decimal(max_leverage),
    )


def make_sizer(
    capital: str = "200",
    leverage: str = "2",
    venue_cap: str = "500",
    total_cap: str = "1000",
) -> PositionSizer:
    return PositionSizer(
        capital_per_position_usd=Decimal(capital),
        leverage=Decimal(leverage),
        per_venue_max_notional_usd=Decimal(venue_cap),
        max_total_notional_usd=Decimal(total_cap),
    )


ZERO = Decimal("0")


class TestPositionSizer:
    def test_happy_path_rounds_down_to_step(self) -> None:
        sizer = make_sizer()
        decision = sizer.size(make_market(), make_market("bybit"), ZERO, ZERO, ZERO)
        assert decision.ok
        # 200 * 2 leverage = 400 USD; 400/50000 = 0.008 → exact at 0.001 step
        assert decision.amount == Decimal("0.008")
        assert decision.notional_usd == Decimal("400.000")

    def test_step_rounding_truncates(self) -> None:
        sizer = make_sizer(capital="333", leverage="1")
        decision = sizer.size(
            make_market(step="0.001"), make_market("bybit", step="0.001"), ZERO, ZERO, ZERO
        )
        assert decision.ok
        # 333/50000 = 0.00666 → 0.006 after truncation to step
        assert decision.amount == Decimal("0.006")

    def test_uses_coarser_step_of_two_venues(self) -> None:
        sizer = make_sizer()
        decision = sizer.size(
            make_market(step="0.001"), make_market("bybit", step="0.005"), ZERO, ZERO, ZERO
        )
        assert decision.ok
        assert decision.amount == Decimal("0.005")

    def test_sub_min_notional_rejected(self) -> None:
        sizer = make_sizer(capital="5", leverage="1")
        decision = sizer.size(
            make_market(min_notional="10", step="0.0001"),
            make_market("bybit", min_notional="10", step="0.0001"),
            ZERO,
            ZERO,
            ZERO,
        )
        assert not decision.ok
        assert "min notional" in (decision.reason or "")

    def test_min_amount_rejected(self) -> None:
        sizer = make_sizer(capital="20", leverage="1")
        decision = sizer.size(
            make_market(min_amount="0.01", step="0.0001"),
            make_market("bybit", step="0.0001"),
            ZERO,
            ZERO,
            ZERO,
        )
        assert not decision.ok
        assert decision.reason == "amount below venue minimum"

    def test_amount_rounds_to_zero_rejected(self) -> None:
        sizer = make_sizer(capital="20", leverage="1")
        decision = sizer.size(
            make_market(step="0.001"),  # 20/50000 = 0.0004 < one step
            make_market("bybit", step="0.001"),
            ZERO,
            ZERO,
            ZERO,
        )
        assert not decision.ok
        assert "rounds to zero" in (decision.reason or "")

    def test_venue_cap_limits_notional(self) -> None:
        sizer = make_sizer(capital="400", leverage="2", venue_cap="500")
        decision = sizer.size(
            make_market(), make_market("bybit"), Decimal("400"), ZERO, ZERO
        )
        assert decision.ok
        # long venue headroom 100 < target 800
        assert decision.notional_usd <= Decimal("100")

    def test_total_cap_exhausted_rejected(self) -> None:
        sizer = make_sizer(total_cap="1000")
        decision = sizer.size(
            make_market(), make_market("bybit"), ZERO, ZERO, Decimal("1000")
        )
        assert not decision.ok
        assert decision.reason == "notional caps exhausted"

    def test_leverage_capped_by_venue(self) -> None:
        sizer = make_sizer(capital="200", leverage="5")
        decision = sizer.size(
            make_market(max_leverage="2"), make_market("bybit", max_leverage="10"),
            ZERO, ZERO, ZERO,
        )
        assert decision.ok
        # leverage limited to 2 → 400 notional, not 1000
        assert decision.notional_usd == Decimal("400.000")

    def test_invalid_config_rejected(self) -> None:
        with pytest.raises(ValueError, match="capital_per_position_usd"):
            make_sizer(capital="0")
        with pytest.raises(ValueError, match="leverage"):
            make_sizer(leverage="0.5")
