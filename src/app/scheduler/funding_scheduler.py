from __future__ import annotations

import asyncio
import time

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.application.use_cases.notify_alerts import NotifyAlertsUseCase
from app.application.use_cases.scan_funding import ScanFundingUseCase
from app.application.use_cases.send_reliable_digest import SendReliableDigestUseCase

logger = structlog.get_logger(__name__)


class FundingScheduler:
    """Drives the periodic scan → alert pipeline and the separate reliable digest.

    Two independent APScheduler jobs run on their own cadences:
    - funding_scan  : fast cycle (check_interval_seconds)
    - reliable_digest: slow cycle (digest_interval_seconds)
    """

    SCAN_JOB_ID = "funding_scan"
    DIGEST_JOB_ID = "reliable_digest"

    def __init__(
        self,
        scan_use_case: ScanFundingUseCase,
        notify_use_case: NotifyAlertsUseCase,
        reliable_digest_use_case: SendReliableDigestUseCase,
        interval_seconds: int,
        digest_interval_seconds: int,
        enable_scan_alerts: bool = True,
    ) -> None:
        self._scan = scan_use_case
        self._notify = notify_use_case
        self._digest = reliable_digest_use_case
        self._interval = interval_seconds
        self._digest_interval = digest_interval_seconds
        self._enable_scan_alerts = enable_scan_alerts
        self._scheduler = AsyncIOScheduler(timezone="UTC")
        self._running = False

    def start(self) -> None:
        self._scheduler.add_job(
            self._run_cycle,
            trigger=IntervalTrigger(seconds=self._interval),
            id=self.SCAN_JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self._scheduler.add_job(
            self._run_digest,
            trigger=IntervalTrigger(seconds=self._digest_interval),
            id=self.DIGEST_JOB_ID,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self._scheduler.start()
        self._running = True
        logger.info(
            "scheduler_started",
            interval_seconds=self._interval,
            digest_interval_seconds=self._digest_interval,
        )

    def stop(self) -> None:
        if self._running:
            self._scheduler.shutdown(wait=False)
            self._running = False
            logger.info("scheduler_stopped")

    @property
    def is_running(self) -> bool:
        return self._running

    async def run_once(self, send_alerts: bool = True) -> None:
        """Execute a single scan cycle (useful for testing and initial warm-up)."""
        await self._run_cycle(send_alerts=send_alerts)

    async def _run_cycle(self, send_alerts: bool = True) -> None:
        start = time.monotonic()
        log = logger.bind(cycle_id=f"scan_{int(start)}")
        log.info("funding_cycle_start")

        try:
            alerts = await self._scan.execute()
            if send_alerts and self._enable_scan_alerts and alerts:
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

    async def _run_digest(self) -> None:
        start = time.monotonic()
        logger.info("reliable_digest_start")
        try:
            await self._digest.execute()
            duration_ms = int((time.monotonic() - start) * 1000)
            logger.info("reliable_digest_complete", duration_ms=duration_ms)
        except asyncio.CancelledError:
            raise
        except Exception:
            duration_ms = int((time.monotonic() - start) * 1000)
            logger.exception("reliable_digest_failed", duration_ms=duration_ms)
