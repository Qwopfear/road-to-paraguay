from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field


class MarketInfo(BaseModel):
    """Venue trading constraints for one market, as needed by the sizer."""

    model_config = {"frozen": True}

    venue: str
    symbol: str
    price: Decimal = Field(gt=0, description="Last/mark price for sizing")
    min_notional_usd: Decimal = Decimal("0")
    min_amount: Decimal = Decimal("0")
    amount_step: Decimal = Field(
        default=Decimal("0"), description="Base-asset quantity step (0 = no constraint)"
    )
    max_leverage: Decimal = Decimal("1")


class FundingInfo(BaseModel):
    """Live funding snapshot for one market on one venue."""

    model_config = {"frozen": True}

    venue: str
    symbol: str
    rate: Decimal = Field(description="Per-interval funding rate (fraction, not %)")
    interval_hours: Decimal = Decimal("8")
    mark_price: Decimal = Field(gt=0)

    @property
    def rate_bps_per_day(self) -> Decimal:
        """Funding expressed in bps per 24h — venue-interval agnostic."""
        intervals_per_day = Decimal("24") / self.interval_hours
        return self.rate * intervals_per_day * Decimal("10000")


class ExchangePosition(BaseModel):
    """A live position as reported by the venue (reconciliation source of truth)."""

    model_config = {"frozen": True}

    venue: str
    symbol: str
    side: str  # "long" | "short"
    amount: Decimal = Field(gt=0, description="Base-asset quantity, absolute")
    entry_price: Decimal = Field(gt=0)
    mark_price: Decimal = Field(gt=0)
    unrealized_pnl_usd: Decimal = Decimal("0")
