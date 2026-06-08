from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class LogFormat(str, Enum):
    JSON = "json"
    CONSOLE = "console"


class AppEnvironment(str, Enum):
    DEVELOPMENT = "development"
    PRODUCTION = "production"
    TEST = "test"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        env_ignore_empty=True,
    )

    # ─── Telegram ──────────────────────────────────────────────────────────────
    telegram_bot_token: str = Field(..., description="Telegram bot token from @BotFather")
    telegram_chat_id: str = Field(..., description="Target chat/group ID")

    # ─── Loris Tools API ───────────────────────────────────────────────────────
    loris_api_base_url: str = Field(
        default="https://api.loris.tools",
        description="Base URL for the Loris Tools API",
    )
    loris_api_key: str = Field(default="", description="API key (if required)")
    loris_api_timeout_seconds: float = Field(default=10.0, gt=0)
    loris_api_max_retries: int = Field(default=3, ge=1, le=10)

    # ─── Scheduler ─────────────────────────────────────────────────────────────
    check_interval_seconds: int = Field(default=60, ge=10)
    digest_interval_seconds: int = Field(default=3600, ge=60)
    enable_scan_alerts: bool = Field(default=True)

    # ─── Alert thresholds ──────────────────────────────────────────────────────
    min_spread_bps: Decimal = Field(default=Decimal("20"))
    min_apy: Decimal = Field(default=Decimal("100"))
    top_n_opportunities: int = Field(default=10, ge=1)
    persistent_opportunity_min_checks: int = Field(default=3, ge=2)
    max_alerts_per_cycle: int = Field(
        default=10,
        ge=1,
        description="Cap on alerts sent to notifiers per scan; top-ranked by severity then APY",
    )

    # ─── Reliability digest ────────────────────────────────────────────────────
    reliability_window_hours: int = Field(default=168, ge=1)
    min_reliability: Decimal = Field(default=Decimal("0.5"))
    reliability_weight_positive_fraction: Decimal = Field(default=Decimal("0.6"))
    reliability_weight_volatility: Decimal = Field(default=Decimal("0.2"))
    reliability_weight_completeness: Decimal = Field(default=Decimal("0.2"))
    historical_db_path: str = Field(default="data/historical_funding.db")

    # ─── Filtering ─────────────────────────────────────────────────────────────
    # NoDecode: pass the raw CSV string to parse_csv instead of JSON-decoding it.
    watch_exchanges: Annotated[list[str], NoDecode] = Field(default_factory=list)
    watch_symbols: Annotated[list[str], NoDecode] = Field(default_factory=list)
    max_oi_rank: int = Field(default=0, ge=0)
    # Allowlist of exchanges with a verified programmatic interface (API/contract)
    # for automated execution. Empty = allow all. Both legs must be tradeable.
    tradeable_exchanges: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # ─── Observability ─────────────────────────────────────────────────────────
    log_level: str = Field(default="INFO")
    log_format: LogFormat = Field(default=LogFormat.JSON)
    health_port: int = Field(default=8082, ge=1024, le=65535)

    # ─── Application ───────────────────────────────────────────────────────────
    app_env: AppEnvironment = Field(default=AppEnvironment.PRODUCTION)
    dry_run: bool = Field(default=False)

    @field_validator("watch_exchanges", "watch_symbols", "tradeable_exchanges", mode="before")
    @classmethod
    def parse_csv(cls, v: str | list[str]) -> list[str]:
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @property
    def is_development(self) -> bool:
        return self.app_env == AppEnvironment.DEVELOPMENT

    @property
    def is_test(self) -> bool:
        return self.app_env == AppEnvironment.TEST
