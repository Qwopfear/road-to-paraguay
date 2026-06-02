from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class SpreadThresholdStrategy(AlertStrategy):
    """Fires when spread_bps exceeds the configured minimum threshold."""

    def __init__(self, min_spread_bps: Decimal, enabled: bool = True) -> None:
        self._min_spread_bps = min_spread_bps
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "spread_threshold"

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
        if opportunity.spread_bps < self._min_spread_bps:
            return None

        severity = (
            AlertSeverity.CRITICAL
            if opportunity.spread_bps >= self._min_spread_bps * Decimal("2")
            else AlertSeverity.WARNING
        )

        return Alert(
            alert_type=AlertType.SPREAD_THRESHOLD,
            severity=severity,
            opportunity_id=opportunity.opportunity_id,
            symbol=opportunity.symbol,
            long_exchange=opportunity.long_exchange,
            short_exchange=opportunity.short_exchange,
            spread_bps=float(opportunity.spread_bps),
            apy=float(opportunity.apy),
            message=(
                f"Spread {opportunity.spread_bps:.1f} bps exceeds "
                f"threshold {self._min_spread_bps} bps"
            ),
            strategy_name=self.name,
            triggered_at=datetime.utcnow(),
            metadata={"threshold_bps": float(self._min_spread_bps)},
        )
