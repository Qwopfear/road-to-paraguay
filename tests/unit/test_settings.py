"""Unit tests for Settings validation."""
from __future__ import annotations

import os
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.infrastructure.config.settings import AppEnvironment, LogFormat, Settings


def make_settings(**overrides: object) -> Settings:
    base = {
        "telegram_bot_token": "test:token",
        "telegram_chat_id": "-100123456",
    }
    base.update(overrides)
    return Settings.model_validate(base)


class TestSettings:
    def test_required_telegram_fields(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: pytest.Path
    ) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
        monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
        with pytest.raises(ValidationError):
            Settings.model_validate({})

    def test_defaults_are_sensible(self) -> None:
        s = make_settings()
        assert s.check_interval_seconds == 60
        assert s.min_spread_bps == Decimal("20")
        assert s.min_apy == Decimal("100")
        assert s.dry_run is False

    def test_csv_parsing_for_exchanges(self) -> None:
        s = make_settings(watch_exchanges="hyperliquid, binance, okx")
        assert s.watch_exchanges == ["hyperliquid", "binance", "okx"]

    def test_empty_csv_gives_empty_list(self) -> None:
        s = make_settings(watch_exchanges="")
        assert s.watch_exchanges == []

    def test_csv_parsing_for_symbols(self) -> None:
        s = make_settings(watch_symbols="BTC,ETH,SOL")
        assert s.watch_symbols == ["BTC", "ETH", "SOL"]

    def test_log_format_enum(self) -> None:
        s = make_settings(log_format="console")
        assert s.log_format == LogFormat.CONSOLE

    def test_app_env_enum(self) -> None:
        s = make_settings(app_env="development")
        assert s.app_env == AppEnvironment.DEVELOPMENT
        assert s.is_development is True

    def test_is_test_property(self) -> None:
        s = make_settings(app_env="test")
        assert s.is_test is True

    def test_invalid_check_interval_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_settings(check_interval_seconds=5)  # below minimum of 10

    def test_invalid_health_port_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_settings(health_port=80)  # below minimum of 1024
