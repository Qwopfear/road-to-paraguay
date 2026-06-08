from __future__ import annotations

import asyncio

import structlog
from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import RetryAfter, TelegramError

from app.application.interfaces.notifier import Notifier
from app.domain.entities.alert import Alert
from app.infrastructure.exceptions import NotificationError
from app.infrastructure.notifications.formatters import format_telegram_message

logger = structlog.get_logger(__name__)

_MAX_MESSAGE_LENGTH = 4096
_BATCH_DELAY_SECONDS = 0.05  # avoid flooding Telegram's rate limit


class TelegramNotifier(Notifier):
    """Sends alerts to a Telegram chat via the Bot API.

    Handles:
    - MarkdownV2 message formatting
    - RetryAfter (flood control) with automatic back-off
    - Message truncation for oversized payloads
    """

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        dry_run: bool = False,
    ) -> None:
        self._bot = Bot(token=bot_token)
        self._chat_id = chat_id
        self._dry_run = dry_run

    async def send(self, alert: Alert) -> None:
        message = format_telegram_message(alert)
        await self._dispatch(message, alert_id=alert.id)

    async def send_batch(self, alerts: list[Alert]) -> None:
        for alert in alerts:
            await self.send(alert)
            await asyncio.sleep(_BATCH_DELAY_SECONDS)

    async def send_text(self, text: str) -> None:
        await self._dispatch(text, parse_mode=None)

    async def send_html(self, html: str) -> None:
        await self._dispatch(html, parse_mode=ParseMode.HTML)

    async def health_check(self) -> bool:
        try:
            bot_info = await self._bot.get_me()
            return bot_info is not None
        except TelegramError:
            logger.warning("telegram_health_check_failed")
            return False

    async def _dispatch(
        self,
        message: str,
        alert_id: str = "",
        parse_mode: str | None = ParseMode.MARKDOWN_V2,
    ) -> None:
        if self._dry_run:
            logger.info("dry_run_telegram_message", alert_id=alert_id, preview=message[:200])
            return

        truncated = message[:_MAX_MESSAGE_LENGTH]

        try:
            await self._bot.send_message(
                chat_id=self._chat_id,
                text=truncated,
                parse_mode=parse_mode,
            )
            logger.debug("telegram_message_sent", alert_id=alert_id)
        except RetryAfter as exc:
            logger.warning("telegram_rate_limited", retry_after=exc.retry_after)
            await asyncio.sleep(exc.retry_after + 1)
            await self._bot.send_message(
                chat_id=self._chat_id,
                text=truncated,
                parse_mode=parse_mode,
            )
        except TelegramError as exc:
            logger.error("telegram_send_failed", alert_id=alert_id, error=str(exc))
            raise NotificationError(f"Telegram delivery failed: {exc}") from exc
