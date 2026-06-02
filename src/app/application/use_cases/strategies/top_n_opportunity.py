from __future__ import annotations

from datetime import datetime

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class TopNOpportunityStrategy(AlertStrategy):
    """Fires when a symbol enters the top-N opportunities (ranked by APY)."""

    def __init__(self, top_n: int, enabled: bool = True) -> None:
        if top_n < 1:
            raise ValueError("top_n must be >= 1")
        self._top_n = top_n
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "top_n_opportunity"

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

        all_opps = await repository.get_all()
        sorted_by_apy = sorted(all_opps, key=lambda o: o.apy, reverse=True)
        top_ids = {o.opportunity_id for o in sorted_by_apy[: self._top_n]}

        if opportunity.opportunity_id not in top_ids:
            return None

        rank = next(
            (i + 1 for i, o in enumerate(sorted_by_apy) if o.opportunity_id == opportunity.opportunity_id),
            None,
        )

        return Alert(
            alert_type=AlertType.TOP_N_OPPORTUNITY,
            severity=AlertSeverity.INFO,
            opportunity_id=opportunity.opportunity_id,
            symbol=opportunity.symbol,
            long_exchange=opportunity.long_exchange,
            short_exchange=opportunity.short_exchange,
            spread_bps=float(opportunity.spread_bps),
            apy=float(opportunity.apy),
            message=f"{opportunity.symbol} is ranked #{rank} by APY (top {self._top_n})",
            strategy_name=self.name,
            triggered_at=datetime.utcnow(),
            metadata={"rank": rank or 0, "top_n": self._top_n},
        )
