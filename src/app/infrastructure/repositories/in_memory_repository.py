from __future__ import annotations

import asyncio
from collections import OrderedDict

from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class InMemoryOpportunityRepository(OpportunityRepository):
    """Thread-safe in-memory repository backed by an OrderedDict.

    Suitable for development and single-process deployments.
    Replace with PostgresOpportunityRepository or RedisOpportunityRepository
    for multi-instance or persistent deployments.
    """

    def __init__(self) -> None:
        self._store: OrderedDict[str, FundingOpportunity] = OrderedDict()
        self._lock = asyncio.Lock()

    async def get(self, opportunity_id: str) -> FundingOpportunity | None:
        async with self._lock:
            return self._store.get(opportunity_id)

    async def get_all(self) -> list[FundingOpportunity]:
        async with self._lock:
            return list(self._store.values())

    async def save(self, opportunity: FundingOpportunity) -> None:
        async with self._lock:
            self._store[opportunity.opportunity_id] = opportunity

    async def delete(self, opportunity_id: str) -> None:
        async with self._lock:
            self._store.pop(opportunity_id, None)

    async def exists(self, opportunity_id: str) -> bool:
        async with self._lock:
            return opportunity_id in self._store

    async def get_by_symbol(self, symbol: str) -> list[FundingOpportunity]:
        async with self._lock:
            return [
                opp for opp in self._store.values()
                if opp.symbol.upper() == symbol.upper()
            ]

    async def count(self) -> int:
        async with self._lock:
            return len(self._store)
