from __future__ import annotations

import asyncio

import structlog

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository

logger = structlog.get_logger(__name__)


class AlertEngine:
    """Runs all registered strategies against an opportunity and collects alerts.

    Strategies are evaluated concurrently. A single strategy failure is logged
    but does not block others — partial results are returned.
    """

    def __init__(self, strategies: list[AlertStrategy]) -> None:
        self._strategies = [s for s in strategies if s.is_enabled]
        logger.info(
            "alert_engine_initialized",
            active_strategies=[s.name for s in self._strategies],
        )

    async def evaluate(
        self,
        opportunity: FundingOpportunity,
        repository: OpportunityRepository,
    ) -> list[Alert]:
        tasks = [
            self._safe_evaluate(strategy, opportunity, repository)
            for strategy in self._strategies
        ]
        results = await asyncio.gather(*tasks)
        return [alert for alert in results if alert is not None]

    async def evaluate_many(
        self,
        opportunities: list[FundingOpportunity],
        repository: OpportunityRepository,
    ) -> list[Alert]:
        all_alerts: list[Alert] = []
        for opportunity in opportunities:
            alerts = await self.evaluate(opportunity, repository)
            all_alerts.extend(alerts)
        return all_alerts

    async def _safe_evaluate(
        self,
        strategy: AlertStrategy,
        opportunity: FundingOpportunity,
        repository: OpportunityRepository,
    ) -> Alert | None:
        try:
            return await strategy.evaluate(opportunity, repository)
        except Exception:
            logger.exception(
                "strategy_evaluation_failed",
                strategy=strategy.name,
                opportunity_id=opportunity.opportunity_id,
            )
            return None

    @property
    def strategy_count(self) -> int:
        return len(self._strategies)
