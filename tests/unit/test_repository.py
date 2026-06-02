"""Unit tests for InMemoryOpportunityRepository."""
from __future__ import annotations

import asyncio

import pytest

from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from tests.fixtures.funding_data import make_opportunity


class TestInMemoryRepository:
    async def test_save_and_get(self) -> None:
        repo = InMemoryOpportunityRepository()
        opp = make_opportunity(symbol="BTC")
        await repo.save(opp)
        result = await repo.get(opp.opportunity_id)
        assert result is not None
        assert result.symbol == "BTC"

    async def test_get_nonexistent_returns_none(self) -> None:
        repo = InMemoryOpportunityRepository()
        assert await repo.get("nonexistent:a:b") is None

    async def test_get_all(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity(symbol="BTC"))
        await repo.save(make_opportunity(symbol="ETH"))
        all_opps = await repo.get_all()
        assert len(all_opps) == 2

    async def test_delete(self) -> None:
        repo = InMemoryOpportunityRepository()
        opp = make_opportunity(symbol="BTC")
        await repo.save(opp)
        await repo.delete(opp.opportunity_id)
        assert await repo.get(opp.opportunity_id) is None

    async def test_delete_nonexistent_is_idempotent(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.delete("nonexistent:a:b")  # should not raise

    async def test_exists_true(self) -> None:
        repo = InMemoryOpportunityRepository()
        opp = make_opportunity(symbol="BTC")
        await repo.save(opp)
        assert await repo.exists(opp.opportunity_id) is True

    async def test_exists_false(self) -> None:
        repo = InMemoryOpportunityRepository()
        assert await repo.exists("nonexistent:a:b") is False

    async def test_get_by_symbol(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity(symbol="BTC", long_exchange="a", short_exchange="b"))
        await repo.save(make_opportunity(symbol="BTC", long_exchange="c", short_exchange="d"))
        await repo.save(make_opportunity(symbol="ETH"))

        btc_opps = await repo.get_by_symbol("BTC")
        assert len(btc_opps) == 2

    async def test_get_by_symbol_case_insensitive(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity(symbol="BTC"))
        assert len(await repo.get_by_symbol("btc")) == 1

    async def test_count(self) -> None:
        repo = InMemoryOpportunityRepository()
        assert await repo.count() == 0
        await repo.save(make_opportunity(symbol="BTC"))
        await repo.save(make_opportunity(symbol="ETH"))
        assert await repo.count() == 2

    async def test_concurrent_saves_are_safe(self) -> None:
        repo = InMemoryOpportunityRepository()
        opps = [make_opportunity(symbol=f"TOKEN{i}", long_exchange=f"ex{i}", short_exchange="binance") for i in range(20)]
        await asyncio.gather(*[repo.save(o) for o in opps])
        assert await repo.count() == 20
