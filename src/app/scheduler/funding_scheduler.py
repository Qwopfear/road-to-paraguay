from __future__ import annotations

import asyncio
import time

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.application.use_cases.notify_alerts import NotifyAlertsUseCase
from app.application.use_cases.scan_funding import ScanFundingUseCase
from app.application.use_cases.send_digest import SendFundingDigestUseCase

logger = structlog.get_logger(__name__)


class FundingScheduler:
    """Drives the periodic funding scan → alert → notify pipeline.

    Uses APScheduler (asyncio backend) so the job runs inside the
    existing event loop without blocking it.
    """

    JOB_ID = "funding_scan"

    def __init__(
        self,
        scan_use_case: ScanFundingUseCase,
        notify_use_case: NotifyAlertsUseCase,
        digest_use_case: SendFundingDigestUseCase,
        interval_seconds: int,
    ) -> None:
        self._scan = scan_use_case
        self._notify = notify_use_case
        self._digest = digest_use_case
        self._interval = interval_seconds
        self._scheduler = AsyncIOScheduler(timezone="UTC")
        self._running = False

    def start(self) -> None:
        self._scheduler.add_job(
            self._run_cycle,
            trigger=IntervalTrigger(seconds=self._interval),
            id=self.JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self._scheduler.start()
        self._running = True
        logger.info("scheduler_started", interval_seconds=self._interval)

    def stop(self) -> None:
        if self._running:
            self._scheduler.shutdown(wait=False)
            self._running = False
            logger.info("scheduler_stopped")

    @property
    def is_running(self) -> bool:
        return self._running

    async def run_once(self, send_alerts: bool = True) -> None:
        """Execute a single scan cycle (useful for testing and initial check)."""
        await self._run_cycle(send_alerts=send_alerts)

    async def _run_cycle(self, send_alerts: bool = True) -> None:
        start = time.monotonic()
        log = logger.bind(cycle_id=f"scan_{int(start)}")
        log.info("funding_cycle_start")

        try:
            alerts = await self._scan.execute()
            await self._digest.execute()
            if send_alerts and alerts:
                await self._notify.execute(alerts)
            duration_ms = int((time.monotonic() - start) * 1000)
            log.info(
                "funding_cycle_complete",
                alerts_fired=len(alerts) if send_alerts else 0,
                duration_ms=duration_ms,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            duration_ms = int((time.monotonic() - start) * 1000)
            log.exception("funding_cycle_failed", duration_ms=duration_ms)
