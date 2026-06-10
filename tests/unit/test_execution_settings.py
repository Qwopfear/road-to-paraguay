"""Unit tests for execution-layer settings."""
from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.infrastructure.config.settings import ExecutionMode, Settings


def make_settings(**overrides: object) -> Settings:
    base = {
        "telegram_bot_token": "test:token",
        "telegram_chat_id": "-100123456",
    }
    base.update(overrides)
    return Settings.model_validate(base)


class TestExecutionSettings:
    def test_execution_disabled_by_default(self) -> None:
        s = make_settings()
        assert s.execution_enabled is False
        assert s.execution_mode is ExecutionMode.PAPER

    def test_safe_risk_defaults(self) -> None:
        s = make_settings()
        assert s.execution_min_apy == Decimal("150")
        assert s.capital_per_position_usd == Decimal("200")
        assert s.max_concurrent_positions == 3
        assert s.max_total_notional_usd == Decimal("1000")
        assert s.stop_loss_bps == Decimal("50")
        assert s.position_db_path == "data/positions.db"

    def test_mode_parsing(self) -> None:
        assert make_settings(execution_mode="testnet").execution_mode is ExecutionMode.TESTNET
        assert make_settings(execution_mode="live").execution_mode is ExecutionMode.LIVE

    def test_invalid_mode_rejected(self) -> None:
        with pytest.raises(ValidationError):
            make_settings(execution_mode="yolo")

    def test_invalid_risk_values_rejected(self) -> None:
        with pytest.raises(ValidationError):
            make_settings(capital_per_position_usd="0")
        with pytest.raises(ValidationError):
            make_settings(leverage="0.5")
        with pytest.raises(ValidationError):
            make_settings(stop_loss_bps="-1")

    def test_credential_slots_default_empty(self) -> None:
        s = make_settings()
        assert s.binance_api_key == ""
        assert s.binance_testnet_api_key == ""
        assert s.hyperliquid_private_key == ""
