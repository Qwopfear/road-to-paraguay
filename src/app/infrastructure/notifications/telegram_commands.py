from __future__ import annotations

import structlog
from telegram import Update
from telegram.ext import Application, CallbackContext, MessageHandler, filters

from app.application.use_cases.send_reliable_digest import SendReliableDigestUseCase

logger = structlog.get_logger(__name__)

_SHOW_ROAD_PATTERN = r"^/show-me-the-road"


class TelegramCommandListener:
    """Polls for incoming Telegram messages and handles bot commands.

    Runs in the same asyncio event loop as the rest of the application.
    Does not conflict with TelegramNotifier — sending and polling are independent.
    """

    def __init__(
        self,
        bot_token: str,
        digest_use_case: SendReliableDigestUseCase,
        dry_run: bool = False,
    ) -> None:
        self._digest = digest_use_case
        self._dry_run = dry_run
        self._application = (
            Application.builder()
            .token(bot_token)
            .build()
        )
        self._application.add_handler(
            MessageHandler(filters.Regex(_SHOW_ROAD_PATTERN), self._on_show_road)
        )

    async def start(self) -> None:
        await self._application.initialize()
        await self._application.start()
        await self._application.updater.start_polling(drop_pending_updates=True)
        logger.info("telegram_command_listener_started")

    async def stop(self) -> None:
        await self._application.updater.stop()
        await self._application.stop()
        await self._application.shutdown()
        logger.info("telegram_command_listener_stopped")

    async def _on_show_road(self, update: Update, context: CallbackContext) -> None:
        user = update.effective_user
        logger.info(
            "command_received",
            command="/show-me-the-road",
            from_user=user.username if user else "unknown",
        )
        if self._dry_run:
            logger.info("dry_run_command_skipped")
            return
        try:
            await self._digest.execute()
        except Exception:
            logger.exception("command_digest_failed")
