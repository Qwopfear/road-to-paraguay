from __future__ import annotations

from datetime import datetime

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class PersistentOpportunityStrategy(AlertStrategy):
    """Fires when an opportunity persists for N or more consecutive checks."""

    def __init__(self, min_consecutive_checks: int, enabled: bool = True) -> None:
        if min_consecutive_checks < 2:
            raise ValueError("min_consecutive_checks must be >= 2")
        self._min_checks = min_consecutive_checks
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "persistent_opportunity"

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
        if opportunity.consecutive_count != self._min_checks:
            # Alert only at exactly the threshold to avoid alert storms
            return None

        return Alert(
            alert_type=AlertType.PERSISTENT_OPPORTUNITY,
            severity=AlertSeverity.WARNING,
            opportunity_id=opportunity.opportunity_id,
            symbol=opportunity.symbol,
            long_exchange=opportunity.long_exchange,
            short_exchange=opportunity.short_exchange,
            spread_bps=float(opportunity.spread_bps),
            apy=float(opportunity.apy),
            message=(
                f"Opportunity persisted for {opportunity.consecutive_count} checks "
                f"({opportunity.symbol} {opportunity.long_exchange}/{opportunity.short_exchange})"
            ),
            strategy_name=self.name,
            triggered_at=datetime.utcnow(),
            metadata={
                "consecutive_count": opportunity.consecutive_count,
                "min_checks_threshold": self._min_checks,
            },
        )
