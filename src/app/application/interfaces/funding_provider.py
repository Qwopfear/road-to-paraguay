from __future__ import annotations

from abc import ABC, abstractmethod

from app.application.dto.funding_dto import FundingOpportunityDTO


class FundingProvider(ABC):
    """Port for fetching funding rate data from any external source."""

    @abstractmethod
    async def fetch_opportunities(self) -> list[FundingOpportunityDTO]: ...

    @abstractmethod
    async def health_check(self) -> bool: ...
