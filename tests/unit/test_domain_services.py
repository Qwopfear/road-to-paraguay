"""Unit tests for domain services."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.services.opportunity_service import OpportunityService
from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from tests.fixtures.funding_data import make_opportunity


@pytest.fixture
def service(repository: InMemoryOpportunityRepository) -> OpportunityService:
    return OpportunityService(repository)


class TestOpportunityService:
    async def test_upsert_new_opportunity(
        self,
        service: OpportunityService,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        opp = make_opportunity(symbol="BTC")
        result = await service.upsert(opp)
        assert result.consecutive_count == 1
        assert await repository.count() == 1

    async def test_upsert_increments_consecutive_count(
        self,
        service: OpportunityService,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        opp = make_opportunity(symbol="BTC")
        await service.upsert(opp)
        result = await service.upsert(opp)
        assert result.consecutive_count == 2

    async def test_upsert_preserves_original_detected_at(
        self,
        service: OpportunityService,
    ) -> None:
        from datetime import datetime
        original_time = datetime(2026, 1, 1, 0, 0, 0)
        opp = make_opportunity(detected_at=original_time)
        await service.upsert(opp)

        later_opp = make_opportunity(detected_at=datetime(2026, 6, 2, 12, 0, 0))
        result = await service.upsert(later_opp)

        assert result.detected_at == original_time
        assert result.consecutive_count == 2

    async def test_remove_stale_removes_absent_opportunities(
        self,
        service: OpportunityService,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        opp_btc = make_opportunity(symbol="BTC")
        opp_eth = make_opportunity(symbol="ETH")
        await repository.save(opp_btc)
        await repository.save(opp_eth)

        removed = await service.remove_stale({opp_btc.opportunity_id})

        assert len(removed) == 1
        assert removed[0].symbol == "ETH"
        assert await repository.count() == 1

    async def test_remove_stale_keeps_current_opportunities(
        self,
        service: OpportunityService,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        opp = make_opportunity(symbol="BTC")
        await repository.save(opp)

        removed = await service.remove_stale({opp.opportunity_id})

        assert removed == []
        assert await repository.count() == 1

    async def test_get_top_by_apy(
        self,
        service: OpportunityService,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        for sym, apy in [("BTC", 300.0), ("ETH", 500.0), ("SOL", 200.0)]:
            await repository.save(make_opportunity(symbol=sym, apy=apy))

        top2 = await service.get_top_by_apy(limit=2)
        assert len(top2) == 2
        assert top2[0].symbol == "ETH"
        assert top2[1].symbol == "BTC"

    async def test_get_top_by_spread(
        self,
        service: OpportunityService,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        for sym, spread in [("BTC", 30.0), ("ETH", 50.0), ("SOL", 10.0)]:
            await repository.save(make_opportunity(symbol=sym, spread_bps=spread))

        top2 = await service.get_top_by_spread(limit=2)
        assert top2[0].symbol == "ETH"
        assert top2[1].symbol == "BTC"
