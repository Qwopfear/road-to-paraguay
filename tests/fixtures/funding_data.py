"""Shared test fixtures for funding domain objects."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.application.dto.funding_dto import FundingOpportunityDTO
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity


def make_opportunity(
    symbol: str = "BTC",
    long_exchange: str = "hyperliquid",
    short_exchange: str = "binance",
    spread_bps: float = 35.0,
    apy: float = 382.0,
    oi_rank: int | None = 1,
    consecutive_count: int = 1,
    detected_at: datetime | None = None,
) -> FundingOpportunity:
    now = detected_at or datetime(2026, 6, 2, 12, 0, 0)
    return FundingOpportunity(
        symbol=symbol,
        long_exchange=long_exchange,
        short_exchange=short_exchange,
        long_rate=Decimal("-0.000150"),
        short_rate=Decimal("0.000200"),
        spread_bps=Decimal(str(spread_bps)),
        apy=Decimal(str(apy)),
        oi_rank=oi_rank,
        detected_at=now,
        last_seen_at=now,
        consecutive_count=consecutive_count,
    )


def make_dto(
    symbol: str = "BTC",
    long_exchange: str = "hyperliquid",
    short_exchange: str = "binance",
    spread_bps: float = 35.0,
    apy: float = 382.0,
) -> FundingOpportunityDTO:
    return FundingOpportunityDTO(
        symbol=symbol,
        long_exchange=long_exchange,
        short_exchange=short_exchange,
        long_rate=Decimal("-0.000150"),
        short_rate=Decimal("0.000200"),
        spread_bps=Decimal(str(spread_bps)),
        apy=Decimal(str(apy)),
        oi_rank=1,
    )


def make_alert(
    symbol: str = "BTC",
    spread_bps: float = 35.0,
    apy: float = 382.0,
    alert_type: AlertType = AlertType.SPREAD_THRESHOLD,
    severity: AlertSeverity = AlertSeverity.WARNING,
) -> Alert:
    opp = make_opportunity(symbol=symbol, spread_bps=spread_bps, apy=apy)
    return Alert(
        alert_type=alert_type,
        severity=severity,
        opportunity_id=opp.opportunity_id,
        symbol=symbol,
        long_exchange="hyperliquid",
        short_exchange="binance",
        spread_bps=spread_bps,
        apy=apy,
        message="Test alert",
        strategy_name="test_strategy",
        triggered_at=datetime(2026, 6, 2, 12, 1, 0),
    )
