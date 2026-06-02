from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import structlog

from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository

logger = structlog.get_logger(__name__)


class OpportunityService:
    """Domain service that manages the lifecycle of funding opportunities."""

    def __init__(self, repository: OpportunityRepository) -> None:
        self._repository = repository

    async def upsert(self, opportunity: FundingOpportunity) -> FundingOpportunity:
        """Insert or update an opportunity, tracking consecutive appearances."""
        existing = await self._repository.get(opportunity.opportunity_id)

        if existing is None:
            await self._repository.save(opportunity)
            logger.debug(
                "new_opportunity_tracked",
                opportunity_id=opportunity.opportunity_id,
                spread_bps=float(opportunity.spread_bps),
            )
            return opportunity

        updated = opportunity.model_copy(
            update={
                "consecutive_count": existing.consecutive_count + 1,
                "detected_at": existing.detected_at,
            }
        )
        await self._repository.save(updated)
        return updated

    async def remove_stale(self, current_ids: set[str]) -> list[FundingOpportunity]:
        """Remove opportunities no longer present; return the removed ones."""
        all_stored = await self._repository.get_all()
        removed: list[FundingOpportunity] = []

        for stored in all_stored:
            if stored.opportunity_id not in current_ids:
                await self._repository.delete(stored.opportunity_id)
                removed.append(stored)
                logger.debug(
                    "opportunity_removed",
                    opportunity_id=stored.opportunity_id,
                    was_consecutive=stored.consecutive_count,
                )

        return removed

    async def get_top_by_apy(self, limit: int = 10) -> list[FundingOpportunity]:
        all_opps = await self._repository.get_all()
        return sorted(all_opps, key=lambda o: o.apy, reverse=True)[:limit]

    async def get_top_by_spread(self, limit: int = 10) -> list[FundingOpportunity]:
        all_opps = await self._repository.get_all()
        return sorted(all_opps, key=lambda o: o.spread_bps, reverse=True)[:limit]
