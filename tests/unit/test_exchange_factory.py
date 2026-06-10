"""Unit tests for ExchangeFactory mode/credential selection."""
from __future__ import annotations

from typing import Any

import pytest

from app.infrastructure.config.settings import Settings
from app.infrastructure.trading.ccxt_exchange import CcxtExchange
from app.infrastructure.trading.exchange_factory import ExchangeFactory
from app.infrastructure.trading.paper_exchange import PaperExchange


class FakeCcxtClient:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.sandbox = False

    def set_sandbox_mode(self, enabled: bool) -> None:
        self.sandbox = enabled


class FakeCcxtModule:
    binanceusdm = FakeCcxtClient
    bybit = FakeCcxtClient
    okx = FakeCcxtClient
    hyperliquid = FakeCcxtClient


def make_settings(**overrides: object) -> Settings:
    base = {
        "telegram_bot_token": "test:token",
        "telegram_chat_id": "-100123456",
        "tradeable_exchanges": "binance,hyperliquid",
        "execution_mode": "paper",
    }
    base.update(overrides)
    return Settings.model_validate(base)


def make_factory(**overrides: object) -> ExchangeFactory:
    return ExchangeFactory(make_settings(**overrides), ccxt_module=FakeCcxtModule())


class TestExchangeFactory:
    def test_paper_mode_builds_paper_exchanges(self) -> None:
        venues = make_factory().build()
        assert set(venues) == {"binance", "hyperliquid"}
        assert all(isinstance(v, PaperExchange) for v in venues.values())

    def test_unsupported_venue_skipped(self) -> None:
        venues = make_factory(tradeable_exchanges="binance,dydx").build()
        assert set(venues) == {"binance"}

    def test_testnet_mode_uses_testnet_slot_and_sandbox(self) -> None:
        venues = make_factory(
            execution_mode="testnet",
            tradeable_exchanges="binance",
            binance_testnet_api_key="tk",
            binance_testnet_api_secret="ts",
        ).build()
        exchange = venues["binance"]
        assert isinstance(exchange, CcxtExchange)
        client = exchange._client  # noqa: SLF001
        assert client.config["apiKey"] == "tk"
        assert client.sandbox is True

    def test_live_mode_uses_live_slot_without_sandbox(self) -> None:
        venues = make_factory(
            execution_mode="live",
            tradeable_exchanges="okx",
            okx_api_key="k",
            okx_api_secret="s",
            okx_api_password="p",
        ).build()
        client = venues["okx"]._client  # noqa: SLF001
        assert client.config["apiKey"] == "k"
        assert client.config["password"] == "p"
        assert client.sandbox is False

    def test_hyperliquid_uses_wallet_credentials(self) -> None:
        venues = make_factory(
            execution_mode="live",
            tradeable_exchanges="hyperliquid",
            hyperliquid_wallet_address="0xabc",
            hyperliquid_private_key="0xkey",
        ).build()
        client = venues["hyperliquid"]._client  # noqa: SLF001
        assert client.config["walletAddress"] == "0xabc"
        assert client.config["privateKey"] == "0xkey"

    def test_missing_credentials_raise(self) -> None:
        factory = make_factory(execution_mode="live", tradeable_exchanges="bybit")
        with pytest.raises(ValueError, match="Missing live credentials for bybit"):
            factory.build()

    def test_missing_testnet_credentials_named_separately(self) -> None:
        factory = make_factory(execution_mode="testnet", tradeable_exchanges="binance")
        with pytest.raises(ValueError, match="Missing testnet credentials"):
            factory.build()

    def test_paper_mode_needs_no_credentials(self) -> None:
        venues = make_factory(execution_mode="paper").build()
        assert venues  # built without any keys configured
