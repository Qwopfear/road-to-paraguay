"""Unit tests for the Loris -> ccxt symbol mapper."""
from __future__ import annotations

import pytest

from app.infrastructure.trading.symbol_mapper import to_ccxt_symbol


class TestToCcxtSymbol:
    def test_usdt_venues(self) -> None:
        assert to_ccxt_symbol("BTC", "binance") == "BTC/USDT:USDT"
        assert to_ccxt_symbol("ETH", "bybit") == "ETH/USDT:USDT"
        assert to_ccxt_symbol("SOL", "okx") == "SOL/USDT:USDT"

    def test_hyperliquid_settles_in_usdc(self) -> None:
        assert to_ccxt_symbol("BTC", "hyperliquid") == "BTC/USDC:USDC"

    def test_normalizes_case_and_whitespace(self) -> None:
        assert to_ccxt_symbol(" btc ", " Binance ") == "BTC/USDT:USDT"

    def test_unknown_venue_defaults_to_usdt(self) -> None:
        assert to_ccxt_symbol("BTC", "dydx") == "BTC/USDT:USDT"

    def test_empty_symbol_rejected(self) -> None:
        with pytest.raises(ValueError, match="Empty symbol"):
            to_ccxt_symbol("  ", "binance")
