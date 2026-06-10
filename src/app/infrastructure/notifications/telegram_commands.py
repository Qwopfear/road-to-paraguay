from __future__ import annotations

import structlog
from app.application.services.execution_state import ExecutionState
from app.application.use_cases.manage_positions import ManagePositionsUseCase
from app.application.use_cases.send_reliable_digest import SendReliableDigestUseCase
from app.domain.repositories.position_repository import PositionRepository
from app.domain.value_objects.position_status import PositionStatus
from app.infrastructure.notifications.formatters import (
    format_execution_status,
    format_pnl_summary,
    format_position_closed,
    format_positions_summary,
)
from telegram import Update
from telegram.ext import (
    Application,
    CallbackContext,
    CommandHandler,
    MessageHandler,
    filters,
)

logger = structlog.get_logger(__name__)

_SHOW_ROAD_PATTERN = r"^/show-me-the-road"


class TelegramCommandListener:
    """Polls for incoming Telegram messages and handles bot commands.

    Runs in the same asyncio event loop as the rest of the application.
    Does not conflict with TelegramNotifier — sending and polling are independent.

    Execution commands (/positions /close /pnl /halt /resume) are registered
    only when the execution layer is wired in (EXECUTION_ENABLED=true).
    """

    def __init__(
        self,
        bot_token: str,
        digest_use_case: SendReliableDigestUseCase,
        dry_run: bool = False,
        position_repository: PositionRepository | None = None,
        manage_positions_use_case: ManagePositionsUseCase | None = None,
        execution_state: ExecutionState | None = None,
    ) -> None:
        self._digest = digest_use_case
        self._dry_run = dry_run
        self._positions = position_repository
        self._manage = manage_positions_use_case
        self._execution_state = execution_state
        self._application = (
            Application.builder()
            .token(bot_token)
            .build()
        )
        self._application.add_handler(
            MessageHandler(filters.Regex(_SHOW_ROAD_PATTERN), self._on_show_road)
        )
        if self._execution_enabled:
            self._application.add_handler(CommandHandler("positions", self._on_positions))
            self._application.add_handler(CommandHandler("close", self._on_close))
            self._application.add_handler(CommandHandler("pnl", self._on_pnl))
            self._application.add_handler(CommandHandler("halt", self._on_halt))
            self._application.add_handler(CommandHandler("resume", self._on_resume))

    @property
    def _execution_enabled(self) -> bool:
        return (
            self._positions is not None
            and self._manage is not None
            and self._execution_state is not None
        )

    async def start(self) -> None:
        await self._application.initialize()
        await self._application.start()
        await self._application.updater.start_polling(drop_pending_updates=True)
        logger.info(
            "telegram_command_listener_started",
            execution_commands=self._execution_enabled,
        )

    async def stop(self) -> None:
        await self._application.updater.stop()
        await self._application.stop()
        await self._application.shutdown()
        logger.info("telegram_command_listener_stopped")

    @staticmethod
    def _command_user(update: Update) -> str:
        user = update.effective_user
        return user.username if user and user.username else "unknown"

    @staticmethod
    async def _reply(update: Update, html: str) -> None:
        message = update.effective_message
        if message is not None:
            await message.reply_html(html)

    async def _on_show_road(self, update: Update, context: CallbackContext) -> None:
        logger.info(
            "command_received",
            command="/show-me-the-road",
            from_user=self._command_user(update),
        )
        if self._dry_run:
            logger.info("dry_run_command_skipped")
            return
        try:
            await self._digest.execute()
        except Exception:
            logger.exception("command_digest_failed")

    async def _on_positions(self, update: Update, context: CallbackContext) -> None:
        logger.info(
            "command_received", command="/positions", from_user=self._command_user(update)
        )
        if self._positions is None:
            return
        try:
            active = await self._positions.get_active()
            await self._reply(update, format_positions_summary(active))
        except Exception:
            logger.exception("command_positions_failed")

    async def _on_close(self, update: Update, context: CallbackContext) -> None:
        user = self._command_user(update)
        args = list(getattr(context, "args", None) or [])
        logger.info("command_received", command="/close", from_user=user, args=args)
        if self._positions is None or self._manage is None:
            return
        if not args:
            await self._reply(update, "Usage: /close &lt;position-id-prefix&gt;")
            return
        prefix = args[0].strip().lower()
        try:
            active = await self._positions.get_active()
            matches = [p for p in active if p.position_id.startswith(prefix)]
            if len(matches) != 1:
                await self._reply(
                    update,
                    f"⚠️ {len(matches)} active positions match "
                    f"<code>{prefix}</code> — need exactly one.",
                )
                return
            closed = await self._manage.close_position(
                matches[0].position_id, f"manual close via Telegram by {user}"
            )
            if closed is None:
                await self._reply(update, "⚠️ Position is not in OPEN state; cannot close.")
                return
            await self._reply(update, format_position_closed(closed))
        except Exception:
            logger.exception("command_close_failed")

    async def _on_pnl(self, update: Update, context: CallbackContext) -> None:
        logger.info("command_received", command="/pnl", from_user=self._command_user(update))
        if self._positions is None:
            return
        try:
            closed = await self._positions.get_by_status(
                PositionStatus.CLOSED, PositionStatus.ROLLED_BACK
            )
            await self._reply(update, format_pnl_summary(closed))
        except Exception:
            logger.exception("command_pnl_failed")

    async def _on_halt(self, update: Update, context: CallbackContext) -> None:
        logger.warning(
            "command_received", command="/halt", from_user=self._command_user(update)
        )
        if self._execution_state is None or self._positions is None:
            return
        try:
            self._execution_state.halt()
            active = await self._positions.get_active()
            await self._reply(update, format_execution_status(True, len(active)))
        except Exception:
            logger.exception("command_halt_failed")

    async def _on_resume(self, update: Update, context: CallbackContext) -> None:
        logger.info(
            "command_received", command="/resume", from_user=self._command_user(update)
        )
        if self._execution_state is None or self._positions is None:
            return
        try:
            self._execution_state.resume()
            active = await self._positions.get_active()
            await self._reply(update, format_execution_status(False, len(active)))
        except Exception:
            logger.exception("command_resume_failed")
