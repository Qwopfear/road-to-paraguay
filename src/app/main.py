from __future__ import annotations

import asyncio
import signal
import sys

import structlog
from app.application.interfaces.trading_exchange import TradingExchange
from app.application.services.alert_engine import AlertEngine
from app.application.services.execution_state import ExecutionState
from app.application.use_cases.manage_positions import ManagePositionsUseCase
from app.application.use_cases.notify_alerts import NotifyAlertsUseCase
from app.application.use_cases.open_position import OpenPositionUseCase
from app.application.use_cases.reconcile_positions import ReconcilePositionsUseCase
from app.application.use_cases.scan_funding import ScanFundingUseCase
from app.application.use_cases.send_reliable_digest import SendReliableDigestUseCase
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
from app.domain.services.execution_policy import ExecutionPolicy
from app.domain.services.exit_policy import ExitPolicy
from app.domain.services.opportunity_service import OpportunityService
from app.domain.services.position_sizer import PositionSizer
from app.domain.services.reliability_service import ReliabilityScorer
from app.infrastructure.clients.loris_api import LorisAPIClient
from app.infrastructure.config.logging import configure_logging
from app.infrastructure.config.settings import Settings
from app.infrastructure.notifications.formatters import format_startup_message
from app.infrastructure.notifications.telegram import TelegramNotifier
from app.infrastructure.notifications.telegram_commands import TelegramCommandListener
from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from app.infrastructure.repositories.sqlite_historical_repository import (
    SqliteHistoricalFundingRepository,
)
from app.infrastructure.repositories.sqlite_position_repository import SqlitePositionRepository
from app.infrastructure.trading.exchange_factory import ExchangeFactory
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
        digest_interval=settings.digest_interval_seconds,
        dry_run=settings.dry_run,
    )

    # ─── Infrastructure ──────────────────────────────────────────────────────
    repository = InMemoryOpportunityRepository()
    historical_repository = SqliteHistoricalFundingRepository(settings.historical_db_path)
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
    scorer = ReliabilityScorer(
        window_hours=settings.reliability_window_hours,
        weight_positive_fraction=settings.reliability_weight_positive_fraction,
        weight_volatility=settings.reliability_weight_volatility,
        weight_completeness=settings.reliability_weight_completeness,
    )

    # ─── Application ─────────────────────────────────────────────────────────
    strategies = build_strategies(settings)
    alert_engine = AlertEngine(strategies)

    scan_use_case = ScanFundingUseCase(
        provider=provider,
        repository=repository,
        opportunity_service=opportunity_service,
        alert_engine=alert_engine,
        historical_repository=historical_repository,
    )
    notify_use_case = NotifyAlertsUseCase(
        notifiers=[notifier],
        max_alerts=settings.max_alerts_per_cycle,
    )
    reliable_digest_use_case = SendReliableDigestUseCase(
        opportunity_repository=repository,
        historical_repository=historical_repository,
        scorer=scorer,
        notifier=notifier,
        top_n=settings.top_n_opportunities,
        min_reliability=settings.min_reliability,
        window_hours=settings.reliability_window_hours,
        tradeable_exchanges=frozenset(settings.tradeable_exchanges),
    )

    # ─── Execution layer (only when EXECUTION_ENABLED) ──────────────────────
    exchanges: dict[str, TradingExchange] = {}
    position_repository = None
    open_position_use_case = None
    manage_positions_use_case = None
    reconcile_use_case = None
    execution_state = None
    if settings.execution_enabled:
        logger.info(
            "execution_layer_enabled",
            mode=settings.execution_mode.value,
            venues=settings.tradeable_exchanges,
        )
        exchanges = ExchangeFactory(settings).build()
        position_repository = SqlitePositionRepository(settings.position_db_path)
        execution_state = ExecutionState()
        open_position_use_case = OpenPositionUseCase(
            exchanges=exchanges,
            repository=position_repository,
            sizer=PositionSizer(
                capital_per_position_usd=settings.capital_per_position_usd,
                leverage=settings.leverage,
                per_venue_max_notional_usd=settings.per_venue_max_notional_usd,
                max_total_notional_usd=settings.max_total_notional_usd,
            ),
            policy=ExecutionPolicy(
                tradeable_exchanges=frozenset(settings.tradeable_exchanges),
                min_apy=settings.execution_min_apy,
                capital_per_position_usd=settings.capital_per_position_usd,
                max_concurrent_positions=settings.max_concurrent_positions,
                max_total_notional_usd=settings.max_total_notional_usd,
                max_oi_rank=settings.max_oi_rank,
            ),
            notifier=notifier,
            min_entry_net_funding_bps=settings.exit_min_funding_bps,
        )
        manage_positions_use_case = ManagePositionsUseCase(
            exchanges=exchanges,
            repository=position_repository,
            exit_policy=ExitPolicy(
                exit_min_funding_bps=settings.exit_min_funding_bps,
                stop_loss_bps=settings.stop_loss_bps,
            ),
            notifier=notifier,
        )
        reconcile_use_case = ReconcilePositionsUseCase(
            exchanges=exchanges,
            repository=position_repository,
            notifier=notifier,
        )

    # ─── Command listener ────────────────────────────────────────────────────
    command_listener = TelegramCommandListener(
        bot_token=settings.telegram_bot_token,
        digest_use_case=reliable_digest_use_case,
        dry_run=settings.dry_run,
        position_repository=position_repository,
        manage_positions_use_case=manage_positions_use_case,
        execution_state=execution_state,
    )

    # ─── Scheduler ───────────────────────────────────────────────────────────
    scheduler = FundingScheduler(
        scan_use_case=scan_use_case,
        notify_use_case=notify_use_case,
        reliable_digest_use_case=reliable_digest_use_case,
        interval_seconds=settings.check_interval_seconds,
        digest_interval_seconds=settings.digest_interval_seconds,
        enable_scan_alerts=settings.enable_scan_alerts,
        open_position_use_case=open_position_use_case,
        manage_positions_use_case=manage_positions_use_case,
        opportunity_repository=repository,
        execution_state=execution_state,
        position_monitor_interval_seconds=settings.position_monitor_interval_seconds,
    )

    # ─── Health server ────────────────────────────────────────────────────────
    health_app = create_health_app(scheduler, provider, [notifier], position_repository)

    # ─── Startup ─────────────────────────────────────────────────────────────
    await notifier.send_text(
        format_startup_message(
            env=settings.app_env.value,
            interval=settings.check_interval_seconds,
            dry_run=settings.dry_run,
        )
    )

    # Reconcile persisted positions against real venue state BEFORE anything
    # can trade — crash recovery must come first.
    if reconcile_use_case is not None:
        await reconcile_use_case.execute()

    scheduler.start()
    await command_listener.start()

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
    await command_listener.stop()
    health_task.cancel()
    await provider.close()  # type: ignore[attr-defined]
    for exchange in exchanges.values():
        await exchange.close()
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
