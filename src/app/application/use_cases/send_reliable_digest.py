from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import structlog

from app.application.interfaces.notifier import Notifier
from app.domain.repositories.historical_repository import HistoricalFundingRepository
from app.domain.repositories.opportunity_repository import OpportunityRepository
from app.domain.services.reliability_service import ReliabilityScorer
from app.infrastructure.notifications.formatters import format_reliable_digest

logger = structlog.get_logger(__name__)


class SendReliableDigestUseCase:
    """Reliability-scored top-10 funding digest on its own cadence.

    Reads the latest opportunities from the in-memory snapshot, scores each one
    against its historical spread window, filters by min_reliability, and sends
    the top-N by reliability-adjusted APY to the configured notifier.
    """

    def __init__(
        self,
        opportunity_repository: OpportunityRepository,
        historical_repository: HistoricalFundingRepository,
        scorer: ReliabilityScorer,
        notifier: Notifier,
        top_n: int = 10,
        min_reliability: Decimal = Decimal("0.5"),
        window_hours: int = 168,
        tradeable_exchanges: frozenset[str] | None = None,
    ) -> None:
        self._opps = opportunity_repository
        self._history = historical_repository
        self._scorer = scorer
        self._notifier = notifier
        self._top_n = top_n
        self._min_reliability = min_reliability
        self._window_hours = window_hours
        # Allowlist of exchanges with a verified programmatic interface. Empty
        # means "allow all" (no filtering). Both legs must be tradeable.
        self._tradeable = frozenset(e.lower() for e in (tradeable_exchanges or ()))

    def _is_tradeable(self, opp) -> bool:
        if not self._tradeable:
            return True
        return (
            opp.long_exchange.lower() in self._tradeable
            and opp.short_exchange.lower() in self._tradeable
        )

    async def execute(self) -> None:
        since: datetime = datetime.now(timezone.utc) - timedelta(hours=self._window_hours)
        opportunities = await self._opps.get_all()

        if not opportunities:
            logger.debug("reliable_digest_skipped", reason="no_opportunities")
            return

        tradeable = [opp for opp in opportunities if self._is_tradeable(opp)]

        scored = []
        for opp in tradeable:
            series = await self._history.get_series(
                symbol=opp.symbol,
                exchanges=[opp.long_exchange, opp.short_exchange],
                since=since,
            )
            scored.append(self._scorer.score(opp, series))

        filtered = [s for s in scored if s.reliability.score >= self._min_reliability]
        top = sorted(filtered, key=lambda s: s.reliability_adjusted_apy, reverse=True)[: self._top_n]

        message = format_reliable_digest(top)
        await self._notifier.send_html(message)
        logger.info(
            "reliable_digest_sent",
            top_count=len(top),
            total_scored=len(scored),
            filtered_count=len(filtered),
            non_tradeable_skipped=len(opportunities) - len(tradeable),
        )
