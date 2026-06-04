"""Unit tests for Telegram message formatting."""
from __future__ import annotations

from decimal import Decimal

from app.domain.entities.alert import AlertSeverity, AlertType
from app.domain.entities.scored_opportunity import ScoredOpportunity
from app.domain.value_objects.reliability import ReliabilityScore
from app.infrastructure.notifications.formatters import format_reliable_digest, format_telegram_message
from tests.fixtures.funding_data import make_alert, make_opportunity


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

    def test_trigger_text_escapes_markdownv2_specials(self) -> None:
        # Regression: unescaped '.' / '(' in the trigger broke MarkdownV2 parsing,
        # causing Telegram to reject every alert ("character '.' is reserved").
        alert = make_alert()
        escaped = alert.model_copy(
            update={"message": "Spread 35.0 bps exceeds threshold (20 bps)!"}
        )
        msg = format_telegram_message(escaped)
        assert "35\\.0" in msg
        assert "\\(20 bps\\)" in msg
        assert "\\!" in msg

    def test_metadata_values_are_escaped(self) -> None:
        alert = make_alert()
        with_meta = alert.model_copy(update={"metadata": {"threshold_bps": "20.0"}})
        msg = format_telegram_message(with_meta)
        assert "20\\.0" in msg


def _make_scored(symbol: str = "BTC", apy: float = 100.0, score: float = 0.8) -> ScoredOpportunity:
    opp = make_opportunity(symbol=symbol, apy=apy)
    rel = ReliabilityScore(
        score=Decimal(str(score)),
        positive_fraction=Decimal("0.9"),
        mean_spread=Decimal("0.0001"),
        volatility=Decimal("0.2"),
        data_completeness=Decimal("0.85"),
        sample_size=100,
    )
    return ScoredOpportunity(
        opportunity=opp,
        reliability=rel,
        reliability_adjusted_apy=(opp.apy * Decimal(str(score))).quantize(Decimal("0.0001")),
    )


class TestFormatReliableDigest:
    def test_empty_list_returns_no_qualifying(self) -> None:
        msg = format_reliable_digest([])
        assert "No qualifying" in msg

    def test_contains_symbol(self) -> None:
        msg = format_reliable_digest([_make_scored("BTC")])
        assert "BTC" in msg

    def test_contains_apy(self) -> None:
        msg = format_reliable_digest([_make_scored(apy=250.0)])
        assert "250.0" in msg

    def test_contains_reliability_score(self) -> None:
        msg = format_reliable_digest([_make_scored(score=0.87)])
        assert "0.87" in msg

    def test_contains_exchanges(self) -> None:
        msg = format_reliable_digest([_make_scored()])
        assert "hyperliquid" in msg
        assert "binance" in msg

    def test_within_telegram_limit(self) -> None:
        scored = [_make_scored(symbol=f"SYM{i}", apy=float(100 - i)) for i in range(10)]
        msg = format_reliable_digest(scored)
        assert len(msg) <= 4096

    def test_at_most_ten_rows(self) -> None:
        scored = [_make_scored(symbol=f"SYM{i}") for i in range(15)]
        msg = format_reliable_digest(scored)
        rank_lines = [line for line in msg.splitlines() if line.strip().startswith("#")]
        assert len(rank_lines) <= 10

    def test_header_present(self) -> None:
        msg = format_reliable_digest([_make_scored()])
        assert "Reliable Funding Digest" in msg

    def test_sample_size_in_output(self) -> None:
        msg = format_reliable_digest([_make_scored()])
        assert "100pts" in msg
