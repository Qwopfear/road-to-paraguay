from __future__ import annotations

import structlog

from app.application.interfaces.notifier import Notifier
from app.domain.repositories.opportunity_repository import OpportunityRepository
from app.infrastructure.notifications.formatters import format_funding_digest

logger = structlog.get_logger(__name__)


class SendFundingDigestUseCase:
    """Reads current opportunities from the repository and sends a digest message."""

    def __init__(self, repository: OpportunityRepository, notifier: Notifier) -> None:
        self._repository = repository
        self._notifier = notifier

    async def execute(self) -> None:
        opportunities = await self._repository.get_all()
        message = format_funding_digest(opportunities)
        await self._notifier.send_text(message)
        logger.debug("funding_digest_sent", opportunity_count=len(opportunities))
