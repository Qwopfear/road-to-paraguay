from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel


class ReliabilityScore(BaseModel):
    """Composite reliability score for a funding spread opportunity."""

    model_config = {"frozen": True}

    score: Decimal
    positive_fraction: Decimal
    mean_spread: Decimal
    volatility: Decimal
    data_completeness: Decimal
    sample_size: int
