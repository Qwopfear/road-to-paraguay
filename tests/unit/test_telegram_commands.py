"""Unit tests for TelegramCommandListener handler logic."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.infrastructure.notifications.telegram_commands import TelegramCommandListener


def _make_listener(dry_run: bool = False) -> tuple[TelegramCommandListener, MagicMock]:
    digest = MagicMock()
    digest.execute = AsyncMock()

    with patch(
        "app.infrastructure.notifications.telegram_commands.Application"
    ) as mock_app_cls:
        mock_app = MagicMock()
        mock_app_cls.builder.return_value.token.return_value.build.return_value = mock_app
        mock_app.add_handler = MagicMock()

        listener = TelegramCommandListener(
            bot_token="fake:token",
            digest_use_case=digest,
            dry_run=dry_run,
        )
        listener._application = mock_app

    return listener, digest


class TestOnShowRoad:
    async def test_triggers_digest(self) -> None:
        listener, digest = _make_listener()
        await listener._on_show_road(MagicMock(), MagicMock())
        digest.execute.assert_awaited_once()

    async def test_dry_run_skips_digest(self) -> None:
        listener, digest = _make_listener(dry_run=True)
        await listener._on_show_road(MagicMock(), MagicMock())
        digest.execute.assert_not_called()

    async def test_digest_exception_does_not_propagate(self) -> None:
        listener, digest = _make_listener()
        digest.execute.side_effect = RuntimeError("boom")
        # Must not raise
        await listener._on_show_road(MagicMock(), MagicMock())


class TestLifecycle:
    async def test_start_initialises_and_polls(self) -> None:
        listener, _ = _make_listener()
        mock_app = listener._application
        mock_app.initialize = AsyncMock()
        mock_app.start = AsyncMock()
        mock_app.updater = MagicMock()
        mock_app.updater.start_polling = AsyncMock()

        await listener.start()

        mock_app.initialize.assert_awaited_once()
        mock_app.start.assert_awaited_once()
        mock_app.updater.start_polling.assert_awaited_once_with(drop_pending_updates=True)

    async def test_stop_shuts_down_cleanly(self) -> None:
        listener, _ = _make_listener()
        mock_app = listener._application
        mock_app.updater = MagicMock()
        mock_app.updater.stop = AsyncMock()
        mock_app.stop = AsyncMock()
        mock_app.shutdown = AsyncMock()

        await listener.stop()

        mock_app.updater.stop.assert_awaited_once()
        mock_app.stop.assert_awaited_once()
        mock_app.shutdown.assert_awaited_once()
