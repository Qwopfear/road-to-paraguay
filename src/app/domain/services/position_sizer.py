from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

from app.domain.value_objects.market import MarketInfo
from pydantic import BaseModel


class SizingDecision(BaseModel):
    """Outcome of sizing one delta-neutral position."""

    model_config = {"frozen": True}

    ok: bool
    amount: Decimal = Decimal("0")
    notional_usd: Decimal = Decimal("0")
    reason: str | None = None

    @classmethod
    def rejected(cls, reason: str) -> SizingDecision:
        return cls(ok=False, reason=reason)


class PositionSizer:
    """Pure sizing logic: target capital + venue constraints -> equal base amount.

    Both legs get the same base-asset quantity (delta-neutral), sized to the
    most restrictive of: per-position capital, per-venue notional cap remaining,
    total notional cap remaining, and both venues' min-notional / min-amount /
    quantity-step rules.
    """

    def __init__(
        self,
        capital_per_position_usd: Decimal,
        leverage: Decimal,
        per_venue_max_notional_usd: Decimal,
        max_total_notional_usd: Decimal,
    ) -> None:
        if capital_per_position_usd <= 0:
            raise ValueError("capital_per_position_usd must be positive")
        if leverage < 1:
            raise ValueError("leverage must be >= 1")
        self._capital = capital_per_position_usd
        self._leverage = leverage
        self._venue_cap = per_venue_max_notional_usd
        self._total_cap = max_total_notional_usd

    def size(
        self,
        long_market: MarketInfo,
        short_market: MarketInfo,
        deployed_long_venue_usd: Decimal,
        deployed_short_venue_usd: Decimal,
        deployed_total_usd: Decimal,
    ) -> SizingDecision:
        leverage = min(
            self._leverage, long_market.max_leverage, short_market.max_leverage
        )
        if leverage < 1:
            return SizingDecision.rejected("venue max leverage below 1")

        target = self._capital * leverage
        venue_headroom = min(
            self._venue_cap - deployed_long_venue_usd,
            self._venue_cap - deployed_short_venue_usd,
        )
        # Total cap counts both legs' notional.
        total_headroom = (self._total_cap - deployed_total_usd) / Decimal("2")
        notional = min(target, venue_headroom, total_headroom)
        if notional <= 0:
            return SizingDecision.rejected("notional caps exhausted")

        # Size against the higher price so the cheaper-venue leg stays under cap too.
        reference_price = max(long_market.price, short_market.price)
        amount = notional / reference_price
        step = max(long_market.amount_step, short_market.amount_step)
        if step > 0:
            amount = (amount / step).to_integral_value(rounding=ROUND_DOWN) * step
        if amount <= 0:
            return SizingDecision.rejected("amount rounds to zero at venue step size")

        min_amount = max(long_market.min_amount, short_market.min_amount)
        if amount < min_amount:
            return SizingDecision.rejected("amount below venue minimum")

        # Re-check min-notional on each venue at its own price after rounding.
        for market in (long_market, short_market):
            if amount * market.price < market.min_notional_usd:
                return SizingDecision.rejected(f"below min notional on {market.venue}")

        return SizingDecision(ok=True, amount=amount, notional_usd=amount * reference_price)
