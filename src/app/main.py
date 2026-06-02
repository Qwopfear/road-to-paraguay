from __future__ import annotations

import asyncio
import signal
import sys
from decimal import Decimal

import structlog

from app.application.services.alert_engine import AlertEngine
from app.application.use_cases.notify_alerts import NotifyAlertsUseCase
from app.application.use_cases.scan_funding import ScanFundingUseCase
from app.application.use_cases.send_digest import SendFundingDigestUseCase
from app.application.use_cases.strategies import (
    APYThresholdStrategy,
    ExchangeSpecificStrategy,
    NewOpportunityStrategy,
    OIRankFilterStrategy,
    OpportunityDisappearedStrategy,
    PersistentOpportunityStrategy,
    SpreadThresholdStrategy,
    TopNOpportunityStrategy,
)
from app.domain.services.opportunity_service import OpportunityService
from app.infrastructure.clients.loris_api import LorisAPIClient
from app.infrastructure.config.logging import configure_logging
from app.infrastructure.config.settings import Settings
from app.infrastructure.notifications.formatters import format_startup_message
from app.infrastructure.notifications.telegram import TelegramNotifier
from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from app.monitoring.health import create_health_app, run_health_server
from app.scheduler.funding_scheduler import FundingScheduler

logger = structlog.get_logger(__name__)


def build_strategies(settings: Settings) -> list:
    """Wire all alert strategies from configuration."""
    return [
        SpreadThresholdStrategy(
            min_spread_bps=settings.min_spread_bps,
        ),
        APYThresholdStrategy(
            min_apy=settings.min_apy,
        ),
        NewOpportunityStrategy(),
        PersistentOpportunityStrategy(
            min_consecutive_checks=settings.persistent_opportunity_min_checks,
        ),
        OpportunityDisappearedStrategy(),
        TopNOpportunityStrategy(
            top_n=settings.top_n_opportunities,
            enabled=settings.top_n_opportunities > 0,
        ),
        ExchangeSpecificStrategy(
            watch_exchanges=settings.watch_exchanges,
            enabled=bool(settings.watch_exchanges),
        ),
        OIRankFilterStrategy(
            max_oi_rank=settings.max_oi_rank,
            enabled=settings.max_oi_rank > 0,
        ),
    ]


async def run_app(settings: Settings) -> None:
    logger.info(
        "application_starting",
        env=settings.app_env.value,
        interval=settings.check_interval_seconds,
        dry_run=settings.dry_run,
    )

    # ─── Infrastructure ──────────────────────────────────────────────────────
    repository = InMemoryOpportunityRepository()
    provider = LorisAPIClient(
        base_url=settings.loris_api_base_url,
        api_key=settings.loris_api_key,
        timeout_seconds=settings.loris_api_timeout_seconds,
        max_retries=settings.loris_api_max_retries,
    )
    notifier = TelegramNotifier(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        dry_run=settings.dry_run,
    )

    # ─── Domain ──────────────────────────────────────────────────────────────
    opportunity_service = OpportunityService(repository)

    # ─── Application ─────────────────────────────────────────────────────────
    strategies = build_strategies(settings)
    alert_engine = AlertEngine(strategies)

    scan_use_case = ScanFundingUseCase(
        provider=provider,
        repository=repository,
        opportunity_service=opportunity_service,
        alert_engine=alert_engine,
    )
    notify_use_case = NotifyAlertsUseCase(notifiers=[notifier])
    digest_use_case = SendFundingDigestUseCase(repository=repository, notifier=notifier)

    # ─── Scheduler ───────────────────────────────────────────────────────────
    scheduler = FundingScheduler(
        scan_use_case=scan_use_case,
        notify_use_case=notify_use_case,
        digest_use_case=digest_use_case,
        interval_seconds=settings.check_interval_seconds,
    )

    # ─── Health server ────────────────────────────────────────────────────────
    health_app = create_health_app(scheduler, provider, [notifier])

    # ─── Startup ─────────────────────────────────────────────────────────────
    await notifier.send_text(
        format_startup_message(
            env=settings.app_env.value,
            interval=settings.check_interval_seconds,
            dry_run=settings.dry_run,
        )
    )

    scheduler.start()

    # Run first scan immediately — suppress alerts (warm-up: everything looks "new")
    await scheduler.run_once(send_alerts=False)

    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _on_shutdown() -> None:
        logger.info("shutdown_signal_received")
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _on_shutdown)

    health_task = asyncio.create_task(
        run_health_server(health_app, settings.health_port),
        name="health_server",
    )

    logger.info("application_ready")

    await stop_event.wait()

    # ─── Graceful shutdown ───────────────────────────────────────────────────
    logger.info("application_stopping")
    scheduler.stop()
    health_task.cancel()
    await provider.close()  # type: ignore[attr-defined]
    logger.info("application_stopped")


def main() -> None:
    settings = Settings()  # type: ignore[call-arg]
    configure_logging(settings.log_level, settings.log_format)
    try:
        asyncio.run(run_app(settings))
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
