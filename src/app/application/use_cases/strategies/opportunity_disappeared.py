from __future__ import annotations

from datetime import datetime

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class OpportunityDisappearedStrategy(AlertStrategy):
    """Fires when a previously tracked opportunity is no longer present.

    This strategy is special: it's evaluated against stale (removed)
    opportunities rather than current ones.
    """

    def __init__(self, min_consecutive_seen: int = 1, enabled: bool = True) -> None:
        self._min_consecutive_seen = min_consecutive_seen
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "opportunity_disappeared"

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
        if opportunity.consecutive_count < self._min_consecutive_seen:
            return None

        return Alert(
            alert_type=AlertType.OPPORTUNITY_DISAPPEARED,
            severity=AlertSeverity.INFO,
            opportunity_id=opportunity.opportunity_id,
            symbol=opportunity.symbol,
            long_exchange=opportunity.long_exchange,
            short_exchange=opportunity.short_exchange,
            spread_bps=float(opportunity.spread_bps),
            apy=float(opportunity.apy),
            message=(
                f"Opportunity closed: {opportunity.symbol} "
                f"({opportunity.long_exchange}/{opportunity.short_exchange}) "
                f"— was active for {opportunity.consecutive_count} checks"
            ),
            strategy_name=self.name,
            triggered_at=datetime.utcnow(),
            metadata={
                "last_consecutive_count": opportunity.consecutive_count,
                "last_seen_at": opportunity.last_seen_at.isoformat(),
            },
        )
