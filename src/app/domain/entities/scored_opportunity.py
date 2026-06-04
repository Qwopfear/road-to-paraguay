from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.value_objects.reliability import ReliabilityScore


class ScoredOpportunity(BaseModel):
    """A funding opportunity decorated with its historical reliability score."""

    model_config = {"frozen": True}

    opportunity: FundingOpportunity
    reliability: ReliabilityScore
    reliability_adjusted_apy: Decimal
