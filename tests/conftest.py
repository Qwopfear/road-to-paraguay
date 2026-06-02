"""Global pytest configuration and shared fixtures."""
from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest
import pytest_asyncio

from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from tests.fixtures.funding_data import make_opportunity


@pytest.fixture
def repository() -> InMemoryOpportunityRepository:
    return InMemoryOpportunityRepository()


@pytest.fixture
async def populated_repository(repository: InMemoryOpportunityRepository) -> InMemoryOpportunityRepository:
    for symbol, exchange_a, exchange_b, apy in [
        ("BTC", "hyperliquid", "binance", Decimal("382")),
        ("ETH", "bybit", "binance", Decimal("210")),
        ("SOL", "hyperliquid", "okx", Decimal("145")),
    ]:
        opp = make_opportunity(
            symbol=symbol,
            long_exchange=exchange_a,
            short_exchange=exchange_b,
            apy=float(apy),
        )
        await repository.save(opp)
    return repository
