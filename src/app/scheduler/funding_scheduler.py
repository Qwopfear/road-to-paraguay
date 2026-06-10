from __future__ import annotations

import asyncio
import time

import structlog
from app.application.services.execution_state import ExecutionState
from app.application.use_cases.manage_positions import ManagePositionsUseCase
from app.application.use_cases.notify_alerts import NotifyAlertsUseCase
from app.application.use_cases.open_position import OpenPositionUseCase
from app.application.use_cases.scan_funding import ScanFundingUseCase
from app.application.use_cases.send_reliable_digest import SendReliableDigestUseCase
from app.domain.repositories.opportunity_repository import OpportunityRepository
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

logger = structlog.get_logger(__name__)


class FundingScheduler:
    """Drives the periodic scan → alert pipeline and the separate reliable digest.

    Independent APScheduler jobs run on their own cadences:
    - funding_scan    : fast cycle (check_interval_seconds)
    - reliable_digest : slow cycle (digest_interval_seconds)
    - position_monitor: execution lifecycle (position_monitor_interval_seconds),
      present only when the execution layer is enabled.

    When execution is enabled, an entry hook runs after each scan: the latest
    opportunity snapshot (ranked by APY) is offered to OpenPositionUseCase,
    unless the runtime /halt switch is on.
    """

    SCAN_JOB_ID = "funding_scan"
    DIGEST_JOB_ID = "reliable_digest"
    POSITION_MONITOR_JOB_ID = "position_monitor"

    def __init__(
        self,
        scan_use_case: ScanFundingUseCase,
        notify_use_case: NotifyAlertsUseCase,
        reliable_digest_use_case: SendReliableDigestUseCase,
        interval_seconds: int,
        digest_interval_seconds: int,
        enable_scan_alerts: bool = True,
        open_position_use_case: OpenPositionUseCase | None = None,
        manage_positions_use_case: ManagePositionsUseCase | None = None,
        opportunity_repository: OpportunityRepository | None = None,
        execution_state: ExecutionState | None = None,
        position_monitor_interval_seconds: int = 120,
    ) -> None:
        self._scan = scan_use_case
        self._notify = notify_use_case
        self._digest = reliable_digest_use_case
        self._interval = interval_seconds
        self._digest_interval = digest_interval_seconds
        self._enable_scan_alerts = enable_scan_alerts
        self._open_positions = open_position_use_case
        self._manage_positions = manage_positions_use_case
        self._opportunities = opportunity_repository
        self._execution_state = execution_state
        self._monitor_interval = position_monitor_interval_seconds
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
        if self._manage_positions is not None:
            self._scheduler.add_job(
                self._run_position_monitor,
                trigger=IntervalTrigger(seconds=self._monitor_interval),
                id=self.POSITION_MONITOR_JOB_ID,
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
            execution_enabled=self._manage_positions is not None,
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
            await self._run_entry_hook()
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

    async def _run_entry_hook(self) -> None:
        """Offer the freshest opportunity snapshot to the execution layer."""
        if self._open_positions is None or self._opportunities is None:
            return
        if self._execution_state is not None and self._execution_state.is_halted:
            logger.debug("entry_hook_skipped", reason="halted")
            return
        try:
            opportunities = await self._opportunities.get_all()
            ranked = sorted(opportunities, key=lambda o: o.apy, reverse=True)
            await self._open_positions.execute(ranked)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("entry_hook_failed")

    async def _run_position_monitor(self) -> None:
        if self._manage_positions is None:
            return
        start = time.monotonic()
        try:
            await self._manage_positions.execute()
            logger.debug(
                "position_monitor_complete",
                duration_ms=int((time.monotonic() - start) * 1000),
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("position_monitor_failed")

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
