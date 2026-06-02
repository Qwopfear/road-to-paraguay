"""Unit tests for DTO validation and coercion."""
from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.application.dto.funding_dto import FundingOpportunityDTO


class TestFundingOpportunityDTO:
    def test_valid_dto_creation(self) -> None:
        dto = FundingOpportunityDTO(
            symbol="BTC",
            long_exchange="hyperliquid",
            short_exchange="binance",
            long_rate=Decimal("-0.000150"),
            short_rate=Decimal("0.000200"),
            spread_bps=Decimal("35.0"),
            apy=Decimal("382.0"),
        )
        assert dto.symbol == "BTC"
        assert dto.spread_bps == Decimal("35.0")

    def test_coerces_float_to_decimal(self) -> None:
        dto = FundingOpportunityDTO(
            symbol="ETH",
            long_exchange="bybit",
            short_exchange="okx",
            long_rate=-0.0001,  # type: ignore[arg-type]
            short_rate=0.0003,  # type: ignore[arg-type]
            spread_bps=40.0,  # type: ignore[arg-type]
            apy=438.0,  # type: ignore[arg-type]
        )
        assert isinstance(dto.spread_bps, Decimal)
        assert isinstance(dto.apy, Decimal)

    def test_strips_whitespace_from_strings(self) -> None:
        dto = FundingOpportunityDTO(
            symbol="  BTC  ",
            long_exchange="  hyperliquid  ",
            short_exchange="  binance  ",
            long_rate=Decimal("-0.0001"),
            short_rate=Decimal("0.0003"),
            spread_bps=Decimal("40"),
            apy=Decimal("438"),
        )
        assert dto.symbol == "BTC"
        assert dto.long_exchange == "hyperliquid"

    def test_optional_fields_default_to_none(self) -> None:
        dto = FundingOpportunityDTO(
            symbol="BTC",
            long_exchange="hyperliquid",
            short_exchange="binance",
            long_rate=Decimal("-0.0001"),
            short_rate=Decimal("0.0003"),
            spread_bps=Decimal("40"),
            apy=Decimal("438"),
        )
        assert dto.oi_rank is None
        assert dto.open_interest is None
        assert dto.volume_24h is None

    def test_immutable(self) -> None:
        dto = FundingOpportunityDTO(
            symbol="BTC",
            long_exchange="hyperliquid",
            short_exchange="binance",
            long_rate=Decimal("-0.0001"),
            short_rate=Decimal("0.0003"),
            spread_bps=Decimal("40"),
            apy=Decimal("438"),
        )
        with pytest.raises(Exception):
            dto.symbol = "ETH"  # type: ignore[misc]
