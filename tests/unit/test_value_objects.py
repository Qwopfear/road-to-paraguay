"""Unit tests for domain value objects."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.value_objects.exchange import Exchange
from app.domain.value_objects.spread import Spread
from app.domain.value_objects.symbol import Symbol


class TestExchange:
    def test_normalises_to_lowercase(self) -> None:
        e = Exchange("Hyperliquid")
        assert e.name == "hyperliquid"

    def test_strips_whitespace(self) -> None:
        e = Exchange("  binance  ")
        assert e.name == "binance"

    def test_str_is_capitalised(self) -> None:
        assert str(Exchange("binance")) == "Binance"

    def test_equality(self) -> None:
        assert Exchange("Binance") == Exchange("binance")

    def test_hashable(self) -> None:
        s = {Exchange("binance"), Exchange("Binance")}
        assert len(s) == 1

    def test_empty_name_raises(self) -> None:
        with pytest.raises(ValueError, match="cannot be empty"):
            Exchange("")

    def test_whitespace_only_raises(self) -> None:
        with pytest.raises(ValueError):
            Exchange("   ")


class TestSymbol:
    def test_normalises_to_uppercase(self) -> None:
        s = Symbol("btc")
        assert s.ticker == "BTC"

    def test_strips_whitespace(self) -> None:
        s = Symbol("  eth  ")
        assert s.ticker == "ETH"

    def test_str_representation(self) -> None:
        assert str(Symbol("sol")) == "SOL"

    def test_equality(self) -> None:
        assert Symbol("BTC") == Symbol("btc")

    def test_hashable(self) -> None:
        s = {Symbol("BTC"), Symbol("btc")}
        assert len(s) == 1

    def test_empty_ticker_raises(self) -> None:
        with pytest.raises(ValueError, match="cannot be empty"):
            Symbol("")


class TestSpread:
    def test_from_rates(self) -> None:
        spread = Spread.from_rates(
            long_rate=Decimal("-0.00015"),
            short_rate=Decimal("0.00035"),
        )
        assert spread.bps == Decimal("5")

    def test_as_percent(self) -> None:
        spread = Spread(bps=Decimal("50"))
        assert spread.as_percent == Decimal("0.5")

    def test_exceeds_threshold_true(self) -> None:
        spread = Spread(bps=Decimal("35"))
        assert spread.exceeds(Decimal("20")) is True

    def test_exceeds_threshold_false(self) -> None:
        spread = Spread(bps=Decimal("15"))
        assert spread.exceeds(Decimal("20")) is False

    def test_exceeds_at_exact_threshold(self) -> None:
        spread = Spread(bps=Decimal("20"))
        assert spread.exceeds(Decimal("20")) is True

    def test_coerces_float(self) -> None:
        spread = Spread(bps=35.0)  # type: ignore[arg-type]
        assert isinstance(spread.bps, Decimal)

    def test_str(self) -> None:
        spread = Spread(bps=Decimal("35.5"))
        assert "35.50" in str(spread)
        assert "bps" in str(spread)
