from __future__ import annotations

import asyncio

import structlog

from app.application.interfaces.notifier import Notifier
from app.domain.entities.alert import Alert

logger = structlog.get_logger(__name__)


class NotifyAlertsUseCase:
    """Dispatches generated alerts to all registered notifiers.

    Failures in one notifier do not affect others. Each notifier is
    called concurrently for efficiency.
    """

    def __init__(self, notifiers: list[Notifier]) -> None:
        self._notifiers = notifiers

    async def execute(self, alerts: list[Alert]) -> None:
        if not alerts:
            return

        tasks = [
            self._send_to_notifier(notifier, alerts)
            for notifier in self._notifiers
        ]
        await asyncio.gather(*tasks)

    async def _send_to_notifier(self, notifier: Notifier, alerts: list[Alert]) -> None:
        try:
            await notifier.send_batch(alerts)
            logger.debug(
                "notifications_sent",
                notifier=type(notifier).__name__,
                count=len(alerts),
            )
        except Exception:
            logger.exception(
                "notifier_failed",
                notifier=type(notifier).__name__,
                alert_count=len(alerts),
            )
