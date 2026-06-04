from __future__ import annotations

import asyncio

import structlog

from app.application.interfaces.notifier import Notifier
from app.domain.entities.alert import Alert, AlertSeverity

logger = structlog.get_logger(__name__)

# Higher = more important; used to rank alerts when capping per cycle.
_SEVERITY_RANK = {
    AlertSeverity.CRITICAL: 3,
    AlertSeverity.WARNING: 2,
    AlertSeverity.INFO: 1,
}


class NotifyAlertsUseCase:
    """Dispatches generated alerts to all registered notifiers.

    Failures in one notifier do not affect others. Each notifier is
    called concurrently for efficiency. At most ``max_alerts`` alerts are
    sent per cycle, keeping the highest-priority ones (severity, then APY)
    so notifiers are not flooded when a scan trips many thresholds.
    """

    def __init__(self, notifiers: list[Notifier], max_alerts: int = 10) -> None:
        self._notifiers = notifiers
        self._max_alerts = max_alerts

    async def execute(self, alerts: list[Alert]) -> None:
        if not alerts:
            return

        selected = self._top_alerts(alerts)
        if len(alerts) > len(selected):
            logger.info(
                "alerts_capped",
                total=len(alerts),
                sent=len(selected),
                max_alerts=self._max_alerts,
            )

        tasks = [
            self._send_to_notifier(notifier, selected)
            for notifier in self._notifiers
        ]
        await asyncio.gather(*tasks)

    def _top_alerts(self, alerts: list[Alert]) -> list[Alert]:
        ranked = sorted(
            alerts,
            key=lambda a: (_SEVERITY_RANK.get(a.severity, 0), a.apy),
            reverse=True,
        )
        return ranked[: self._max_alerts]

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
