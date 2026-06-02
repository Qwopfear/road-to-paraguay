from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


class FundingOpportunityDTO(BaseModel):
    """Data Transfer Object for funding opportunities from external providers.

    This is the boundary between infrastructure and domain. Infrastructure
    populates this; the application layer converts it to domain entities.
    """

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
    fetched_at: datetime = Field(default_factory=datetime.utcnow)

    @field_validator("symbol", "long_exchange", "short_exchange", mode="before")
    @classmethod
    def normalize(cls, v: str) -> str:
        return v.strip()

    @field_validator("spread_bps", "apy", "long_rate", "short_rate", mode="before")
    @classmethod
    def coerce_decimal(cls, v: float | str | Decimal) -> Decimal:
        return Decimal(str(v))
