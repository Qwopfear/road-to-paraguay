from __future__ import annotations

from datetime import datetime

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class OIRankFilterStrategy(AlertStrategy):
    """Fires only when OI rank is within the configured top-N limit."""

    def __init__(self, max_oi_rank: int, enabled: bool = True) -> None:
        self._max_oi_rank = max_oi_rank
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "oi_rank_filter"

    @property
    def is_enabled(self) -> bool:
        return self._enabled and self._max_oi_rank > 0

    async def evaluate(
        self,
        opportunity: FundingOpportunity,
        repository: OpportunityRepository,
    ) -> Alert | None:
        if not self._enabled or self._max_oi_rank <= 0:
            return None
        if opportunity.oi_rank is None:
            return None
        if opportunity.oi_rank > self._max_oi_rank:
            return None

        return Alert(
            alert_type=AlertType.OI_RANK_FILTER,
            severity=AlertSeverity.INFO,
            opportunity_id=opportunity.opportunity_id,
            symbol=opportunity.symbol,
            long_exchange=opportunity.long_exchange,
            short_exchange=opportunity.short_exchange,
            spread_bps=float(opportunity.spread_bps),
            apy=float(opportunity.apy),
            message=(
                f"High-OI opportunity: {opportunity.symbol} ranked #{opportunity.oi_rank} "
                f"(threshold: top {self._max_oi_rank})"
            ),
            strategy_name=self.name,
            triggered_at=datetime.utcnow(),
            metadata={"oi_rank": opportunity.oi_rank, "max_oi_rank": self._max_oi_rank},
        )
