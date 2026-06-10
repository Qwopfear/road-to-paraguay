"""Unit tests for execution-layer notification formatters."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.domain.entities.position import NeutralPosition
from app.infrastructure.notifications.formatters import (
    format_execution_status,
    format_pnl_summary,
    format_position_closed,
    format_position_failed,
    format_position_opened,
    format_position_rolled_back,
    format_positions_summary,
    format_reconcile_mismatch,
    format_rollback_failure,
)
from tests.unit.test_position_entities import make_fill

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)


def make_position() -> NeutralPosition:
    return NeutralPosition(
        symbol="BTC",
        long_venue="hyperliquid",
        short_venue="binance",
        notional_usd=Decimal("400"),
        entry_long_rate=Decimal("-0.0001"),
        entry_short_rate=Decimal("0.0003"),
        entry_apy=Decimal("250"),
        created_at=NOW,
    )


def make_open() -> NeutralPosition:
    return make_position().opened(make_fill("hyperliquid"), make_fill("binance"), NOW)


class TestExecutionFormatters:
    def test_opened_message(self) -> None:
        text = format_position_opened(make_open())
        assert "Opened" in text
        assert "BTC" in text
        assert "hyperliquid" in text
        assert "250.0%" in text

    def test_failed_message(self) -> None:
        text = format_position_failed(make_position().failed("leg A rejected", NOW))
        assert "Entry failed" in text
        assert "No exposure" in text

    def test_rolled_back_message(self) -> None:
        rolled = make_position().rolled_back("leg B failed", NOW, Decimal("-0.7"))
        text = format_position_rolled_back(rolled)
        assert "Rolled back" in text
        assert "$-0.70" in text

    def test_rollback_failure_message(self) -> None:
        text = format_rollback_failure(make_position(), "venue down")
        assert "NAKED EXPOSURE" in text
        assert "venue down" in text

    def test_closed_message_profit_and_loss(self) -> None:
        closed = make_open().closing().closed(Decimal("4.2"), "funding_compressed", NOW)
        assert "🟢" in format_position_closed(closed)
        lost = make_open().closing().closed(Decimal("-1.0"), "stop_loss", NOW)
        assert "🔴" in format_position_closed(lost)

    def test_reconcile_mismatch_escapes_html(self) -> None:
        text = format_reconcile_mismatch(make_position(), "found <weird> state")
        assert "&lt;weird&gt;" in text

    def test_positions_summary(self) -> None:
        text = format_positions_summary([make_position()])
        assert "Active positions</b> (1)" in text
        assert "$400.00/leg" in text
        assert format_positions_summary([]) == "📒 No active positions."

    def test_pnl_summary(self) -> None:
        wins = make_open().closing().closed(Decimal("4.2"), "funding_compressed", NOW)
        loss = make_open().closing().closed(Decimal("-1.2"), "stop_loss", NOW)
        text = format_pnl_summary([wins, loss])
        assert "$3.00" in text
        assert "1 wins / 1 losses" in text
        assert format_pnl_summary([]) == "💰 No realized PnL yet."

    def test_execution_status(self) -> None:
        assert "HALTED" in format_execution_status(True, 2)
        assert "running" in format_execution_status(False, 0)
