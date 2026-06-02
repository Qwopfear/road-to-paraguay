from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, computed_field


class FundingOpportunity(BaseModel):
    """Arbitrage opportunity between two exchanges for a given symbol."""

    model_config = {"frozen": True}

    symbol: str
    long_exchange: str
    short_exchange: str
    long_rate: Decimal
    short_rate: Decimal
    spread_bps: Decimal
    apy: Decimal
    oi_rank: int | None = None
    open_interest: float | None = None
    volume_24h: float | None = None
    detected_at: datetime
    last_seen_at: datetime
    consecutive_count: int = Field(default=1, ge=1)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def opportunity_id(self) -> str:
        return f"{self.symbol.upper()}:{self.long_exchange.lower()}:{self.short_exchange.lower()}"

    def with_consecutive_count(self, count: int) -> "FundingOpportunity":
        return self.model_copy(update={"consecutive_count": count, "last_seen_at": self.last_seen_at})

    def refreshed(self, now: datetime) -> "FundingOpportunity":
        return self.model_copy(update={"last_seen_at": now})

    def __str__(self) -> str:
        return (
            f"{self.symbol} | {self.long_exchange}→{self.short_exchange} "
            f"| {self.spread_bps:.1f} bps | APY {self.apy:.1f}%"
        )
