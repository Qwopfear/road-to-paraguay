"""Unit tests for Telegram message formatting."""
from __future__ import annotations

from app.domain.entities.alert import AlertSeverity, AlertType
from app.infrastructure.notifications.formatters import format_telegram_message
from tests.fixtures.funding_data import make_alert


class TestFormatTelegramMessage:
    def test_contains_symbol(self) -> None:
        alert = make_alert(symbol="BTC")
        msg = format_telegram_message(alert)
        assert "BTC" in msg

    def test_contains_spread(self) -> None:
        alert = make_alert(spread_bps=35.0)
        msg = format_telegram_message(alert)
        assert "35.0" in msg

    def test_contains_apy(self) -> None:
        alert = make_alert(apy=382.0)
        msg = format_telegram_message(alert)
        assert "382.0" in msg

    def test_contains_exchanges(self) -> None:
        alert = make_alert()
        msg = format_telegram_message(alert)
        assert "Hyperliquid" in msg
        assert "Binance" in msg

    def test_contains_date(self) -> None:
        alert = make_alert()
        msg = format_telegram_message(alert)
        assert "2026-06-02" in msg

    def test_critical_alert_has_emergency_emoji(self) -> None:
        alert = make_alert(severity=AlertSeverity.CRITICAL)
        msg = format_telegram_message(alert)
        assert "🚨" in msg

    def test_warning_alert_has_warning_emoji(self) -> None:
        alert = make_alert(severity=AlertSeverity.WARNING)
        msg = format_telegram_message(alert)
        assert "⚠️" in msg

    def test_new_opportunity_has_new_emoji(self) -> None:
        alert = make_alert(alert_type=AlertType.NEW_OPPORTUNITY, severity=AlertSeverity.INFO)
        msg = format_telegram_message(alert)
        assert "🆕" in msg

    def test_message_is_string(self) -> None:
        alert = make_alert()
        msg = format_telegram_message(alert)
        assert isinstance(msg, str)
        assert len(msg) > 0

    def test_message_within_telegram_limit(self) -> None:
        alert = make_alert()
        msg = format_telegram_message(alert)
        assert len(msg) <= 4096
