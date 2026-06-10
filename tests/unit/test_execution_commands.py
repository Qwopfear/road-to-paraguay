"""Unit tests for the execution-related Telegram commands."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.application.services.execution_state import ExecutionState
from app.domain.entities.position import NeutralPosition
from app.domain.value_objects.position_status import PositionStatus
from app.infrastructure.notifications.telegram_commands import TelegramCommandListener
from tests.fixtures.trading import InMemoryPositionRepository
from tests.unit.test_position_entities import make_fill

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)


def make_position(symbol: str = "BTC") -> NeutralPosition:
    return NeutralPosition(
        symbol=symbol,
        long_venue="hyperliquid",
        short_venue="binance",
        notional_usd=Decimal("400"),
        entry_long_rate=Decimal("-0.0001"),
        entry_short_rate=Decimal("0.0003"),
        entry_apy=Decimal("250"),
        created_at=NOW,
    )


class Harness:
    def __init__(self, with_execution: bool = True) -> None:
        self.repository = InMemoryPositionRepository()
        self.state = ExecutionState()
        self.manage = MagicMock()
        self.manage.close_position = AsyncMock(return_value=None)

        with patch(
            "app.infrastructure.notifications.telegram_commands.Application"
        ) as mock_app_cls:
            mock_app = MagicMock()
            mock_app_cls.builder.return_value.token.return_value.build.return_value = mock_app
            self.added_handlers = []
            mock_app.add_handler = self.added_handlers.append
            self.listener = TelegramCommandListener(
                bot_token="fake:token",
                digest_use_case=MagicMock(),
                position_repository=self.repository if with_execution else None,
                manage_positions_use_case=self.manage if with_execution else None,
                execution_state=self.state if with_execution else None,
            )

    def make_update(self) -> MagicMock:
        update = MagicMock()
        update.effective_user.username = "vlad"
        update.effective_message.reply_html = AsyncMock()
        return update

    def replies(self, update: MagicMock) -> list[str]:
        return [call.args[0] for call in update.effective_message.reply_html.call_args_list]


@pytest.fixture
def harness() -> Harness:
    return Harness()


class TestHandlerRegistration:
    def test_execution_commands_registered_when_wired(self, harness: Harness) -> None:
        assert len(harness.added_handlers) == 6  # show-road + 5 execution commands

    def test_no_execution_commands_without_wiring(self) -> None:
        harness = Harness(with_execution=False)
        assert len(harness.added_handlers) == 1


class TestPositionsCommand:
    async def test_lists_active_positions(self, harness: Harness) -> None:
        await harness.repository.save(make_position())
        update = harness.make_update()
        await harness.listener._on_positions(update, MagicMock())
        (reply,) = harness.replies(update)
        assert "Active positions" in reply
        assert "BTC" in reply

    async def test_empty_book(self, harness: Harness) -> None:
        update = harness.make_update()
        await harness.listener._on_positions(update, MagicMock())
        assert "No active positions" in harness.replies(update)[0]


class TestCloseCommand:
    async def test_close_by_prefix(self, harness: Harness) -> None:
        position = make_position()
        await harness.repository.save(position)
        harness.manage.close_position = AsyncMock(return_value=position.failed("x", NOW))

        update = harness.make_update()
        context = MagicMock()
        context.args = [position.position_id[:8]]
        await harness.listener._on_close(update, context)

        harness.manage.close_position.assert_awaited_once()
        called_id, called_reason = harness.manage.close_position.await_args.args
        assert called_id == position.position_id
        assert "vlad" in called_reason

    async def test_close_without_args_shows_usage(self, harness: Harness) -> None:
        update = harness.make_update()
        context = MagicMock()
        context.args = []
        await harness.listener._on_close(update, context)
        assert "Usage" in harness.replies(update)[0]

    async def test_ambiguous_prefix_rejected(self, harness: Harness) -> None:
        update = harness.make_update()
        context = MagicMock()
        context.args = ["nomatch"]
        await harness.listener._on_close(update, context)
        assert "0 active positions match" in harness.replies(update)[0]
        harness.manage.close_position.assert_not_called()

    async def test_unclosable_position_reported(self, harness: Harness) -> None:
        position = make_position()
        await harness.repository.save(position)
        harness.manage.close_position = AsyncMock(return_value=None)
        update = harness.make_update()
        context = MagicMock()
        context.args = [position.position_id[:8]]
        await harness.listener._on_close(update, context)
        assert "cannot close" in harness.replies(update)[0]


class TestHaltResume:
    async def test_halt_sets_state(self, harness: Harness) -> None:
        update = harness.make_update()
        await harness.listener._on_halt(update, MagicMock())
        assert harness.state.is_halted
        assert "HALTED" in harness.replies(update)[0]

    async def test_resume_clears_state(self, harness: Harness) -> None:
        harness.state.halt()
        update = harness.make_update()
        await harness.listener._on_resume(update, MagicMock())
        assert not harness.state.is_halted
        assert "running" in harness.replies(update)[0]


class TestPnlCommand:
    async def test_reports_closed_positions(self, harness: Harness) -> None:
        position = make_position()
        closed = (
            position.opened(make_fill("hyperliquid"), make_fill("binance"), NOW)
            .closing()
            .closed(Decimal("4.2"), "funding_compressed", NOW)
        )
        await harness.repository.save(closed)
        update = harness.make_update()
        await harness.listener._on_pnl(update, MagicMock())
        reply = harness.replies(update)[0]
        assert "Realized PnL" in reply
        assert "4.20" in reply

    async def test_no_realized_pnl(self, harness: Harness) -> None:
        update = harness.make_update()
        await harness.listener._on_pnl(update, MagicMock())
        assert "No realized PnL" in harness.replies(update)[0]

    async def test_handler_errors_do_not_propagate(self, harness: Harness) -> None:
        update = harness.make_update()
        harness.repository.get_by_status = AsyncMock(side_effect=RuntimeError("boom"))  # type: ignore[method-assign]
        await harness.listener._on_pnl(update, MagicMock())  # must not raise
