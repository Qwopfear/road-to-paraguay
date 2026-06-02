from __future__ import annotations

from datetime import datetime

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class NewOpportunityStrategy(AlertStrategy):
    """Fires once when a funding opportunity is seen for the first time."""

    def __init__(self, enabled: bool = True) -> None:
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "new_opportunity"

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
        if opportunity.consecutive_count != 1:
            return None

        return Alert(
            alert_type=AlertType.NEW_OPPORTUNITY,
            severity=AlertSeverity.INFO,
            opportunity_id=opportunity.opportunity_id,
            symbol=opportunity.symbol,
            long_exchange=opportunity.long_exchange,
            short_exchange=opportunity.short_exchange,
            spread_bps=float(opportunity.spread_bps),
            apy=float(opportunity.apy),
            message=f"New opportunity detected: {opportunity.symbol} ({opportunity.long_exchange}/{opportunity.short_exchange})",
            strategy_name=self.name,
            triggered_at=datetime.utcnow(),
            metadata={"first_seen_at": opportunity.detected_at.isoformat()},
        )
