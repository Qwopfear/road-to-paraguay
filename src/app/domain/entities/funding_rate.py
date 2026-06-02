from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


class FundingRate(BaseModel):
    """Single funding rate for a symbol on a specific exchange."""

    model_config = {"frozen": True}

    exchange: str
    symbol: str
    rate: Decimal
    rate_interval_hours: float = Field(default=8.0, gt=0)
    timestamp: datetime

    @field_validator("exchange", "symbol", mode="before")
    @classmethod
    def normalize_string(cls, v: str) -> str:
        return v.strip()

    @property
    def annualized_rate(self) -> Decimal:
        intervals_per_year = Decimal(str(365 * 24 / self.rate_interval_hours))
        return self.rate * intervals_per_year

    @property
    def annualized_pct(self) -> Decimal:
        return self.annualized_rate * Decimal("100")
