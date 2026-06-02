from __future__ import annotations

from datetime import datetime

from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class ExchangeSpecificStrategy(AlertStrategy):
    """Fires only for opportunities involving specific exchanges."""

    def __init__(self, watch_exchanges: list[str], enabled: bool = True) -> None:
        self._watch_exchanges = {e.lower().strip() for e in watch_exchanges}
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "exchange_specific"

    @property
    def is_enabled(self) -> bool:
        return self._enabled and bool(self._watch_exchanges)

    async def evaluate(
        self,
        opportunity: FundingOpportunity,
        repository: OpportunityRepository,
    ) -> Alert | None:
        if not self._enabled or not self._watch_exchanges:
            return None

        long_match = opportunity.long_exchange.lower() in self._watch_exchanges
        short_match = opportunity.short_exchange.lower() in self._watch_exchanges

        if not (long_match or short_match):
            return None

        matched = []
        if long_match:
            matched.append(f"{opportunity.long_exchange} (long)")
        if short_match:
            matched.append(f"{opportunity.short_exchange} (short)")

        return Alert(
            alert_type=AlertType.EXCHANGE_SPECIFIC,
            severity=AlertSeverity.INFO,
            opportunity_id=opportunity.opportunity_id,
            symbol=opportunity.symbol,
            long_exchange=opportunity.long_exchange,
            short_exchange=opportunity.short_exchange,
            spread_bps=float(opportunity.spread_bps),
            apy=float(opportunity.apy),
            message=f"Watched exchange opportunity: {opportunity.symbol} via {', '.join(matched)}",
            strategy_name=self.name,
            triggered_at=datetime.utcnow(),
            metadata={"matched_exchanges": ", ".join(matched)},
        )
