"""Unit tests for domain entities."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.entities.funding_rate import FundingRate
from app.application.dto.alert_dto import AlertDTO


class TestFundingRate:
    def test_annualized_rate(self) -> None:
        rate = FundingRate(
            exchange="binance",
            symbol="BTC",
            rate=Decimal("0.0001"),
            rate_interval_hours=8.0,
            timestamp=datetime(2026, 6, 2),
        )
        expected = Decimal("0.0001") * Decimal(str(365 * 24 / 8))
        assert rate.annualized_rate == expected

    def test_annualized_pct(self) -> None:
        rate = FundingRate(
            exchange="binance",
            symbol="BTC",
            rate=Decimal("0.0001"),
            rate_interval_hours=8.0,
            timestamp=datetime(2026, 6, 2),
        )
        assert rate.annualized_pct == rate.annualized_rate * Decimal("100")

    def test_strip_whitespace(self) -> None:
        rate = FundingRate(
            exchange="  binance  ",
            symbol="  BTC  ",
            rate=Decimal("0.0001"),
            timestamp=datetime(2026, 6, 2),
        )
        assert rate.exchange == "binance"
        assert rate.symbol == "BTC"


class TestFundingOpportunity:
    def _make(self, **kwargs: object) -> FundingOpportunity:
        defaults = dict(
            symbol="BTC",
            long_exchange="hyperliquid",
            short_exchange="binance",
            long_rate=Decimal("-0.00015"),
            short_rate=Decimal("0.00035"),
            spread_bps=Decimal("50"),
            apy=Decimal("547"),
            detected_at=datetime(2026, 6, 2),
            last_seen_at=datetime(2026, 6, 2),
        )
        defaults.update(kwargs)
        return FundingOpportunity(**defaults)  # type: ignore[arg-type]

    def test_opportunity_id_format(self) -> None:
        opp = self._make()
        assert opp.opportunity_id == "BTC:hyperliquid:binance"

    def test_with_consecutive_count(self) -> None:
        opp = self._make()
        updated = opp.with_consecutive_count(5)
        assert updated.consecutive_count == 5

    def test_str_contains_key_fields(self) -> None:
        opp = self._make()
        s = str(opp)
        assert "BTC" in s
        assert "hyperliquid" in s
        assert "binance" in s


class TestAlertDTO:
    def test_alert_dto_creation(self) -> None:
        dto = AlertDTO(
            id="test-id",
            alert_type=AlertType.SPREAD_THRESHOLD,
            severity=AlertSeverity.WARNING,
            opportunity_id="BTC:hyperliquid:binance",
            symbol="BTC",
            long_exchange="hyperliquid",
            short_exchange="binance",
            spread_bps=35.0,
            apy=382.0,
            message="Test",
            strategy_name="spread_threshold",
            triggered_at=datetime(2026, 6, 2),
            metadata={},
        )
        assert dto.symbol == "BTC"
        assert dto.alert_type == AlertType.SPREAD_THRESHOLD
