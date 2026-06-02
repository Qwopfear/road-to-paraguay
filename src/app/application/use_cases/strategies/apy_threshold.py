from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class APYThresholdStrategy(AlertStrategy):
    """Fires when annualised yield exceeds the configured minimum."""

    def __init__(self, min_apy: Decimal, enabled: bool = True) -> None:
        self._min_apy = min_apy
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "apy_threshold"

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    async def evaluate(
        self,
        opportunity: FundingOpportunity,
        repository: OpportunityRepository,
    ) -> Alert | None:
        if not self._enabled:
            return None
        if opportunity.apy < self._min_apy:
            return None

        severity = (
            AlertSeverity.CRITICAL
            if opportunity.apy >= self._min_apy * Decimal("3")
            else AlertSeverity.WARNING
        )

        return Alert(
            alert_type=AlertType.APY_THRESHOLD,
            severity=severity,
            opportunity_id=opportunity.opportunity_id,
            symbol=opportunity.symbol,
            long_exchange=opportunity.long_exchange,
            short_exchange=opportunity.short_exchange,
            spread_bps=float(opportunity.spread_bps),
            apy=float(opportunity.apy),
            message=f"APY {opportunity.apy:.1f}% exceeds threshold {self._min_apy}%",
            strategy_name=self.name,
            triggered_at=datetime.utcnow(),
            metadata={"threshold_apy": float(self._min_apy)},
        )
