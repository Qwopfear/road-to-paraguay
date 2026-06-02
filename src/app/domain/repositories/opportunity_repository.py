from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.entities.funding_opportunity import FundingOpportunity


class OpportunityRepository(ABC):
    """Abstract repository for funding opportunities.

    Concrete implementations can use memory, PostgreSQL, Redis, etc.
    The application layer depends only on this interface.
    """

    @abstractmethod
    async def get(self, opportunity_id: str) -> FundingOpportunity | None: ...

    @abstractmethod
    async def get_all(self) -> list[FundingOpportunity]: ...

    @abstractmethod
    async def save(self, opportunity: FundingOpportunity) -> None: ...

    @abstractmethod
    async def delete(self, opportunity_id: str) -> None: ...

    @abstractmethod
    async def exists(self, opportunity_id: str) -> bool: ...

    @abstractmethod
    async def get_by_symbol(self, symbol: str) -> list[FundingOpportunity]: ...

    @abstractmethod
    async def count(self) -> int: ...
