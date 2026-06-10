"""Unit tests for execution-layer domain entities and value objects."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.entities.order import OrderFill, OrderRequest, OrderSide
from app.domain.entities.position import NeutralPosition
from app.domain.value_objects.market import FundingInfo
from app.domain.value_objects.position_status import PositionStatus

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)


def make_fill(venue: str = "binance", side: OrderSide = OrderSide.BUY) -> OrderFill:
    return OrderFill(
        order_id="o-1",
        venue=venue,
        symbol="BTC/USDT:USDT",
        side=side,
        amount=Decimal("0.01"),
        price=Decimal("50000"),
        fee_usd=Decimal("0.25"),
        filled_at=NOW,
    )


def make_position(**kwargs: object) -> NeutralPosition:
    defaults = dict(
        symbol="BTC",
        long_venue="hyperliquid",
        short_venue="binance",
        notional_usd=Decimal("500"),
        entry_long_rate=Decimal("-0.0001"),
        entry_short_rate=Decimal("0.0003"),
        entry_apy=Decimal("250"),
        created_at=NOW,
    )
    defaults.update(kwargs)
    return NeutralPosition(**defaults)  # type: ignore[arg-type]


class TestOrderEntities:
    def test_side_opposite(self) -> None:
        assert OrderSide.BUY.opposite is OrderSide.SELL
        assert OrderSide.SELL.opposite is OrderSide.BUY

    def test_request_rejects_non_positive_amount(self) -> None:
        with pytest.raises(ValidationError):
            OrderRequest(
                venue="binance",
                symbol="BTC/USDT:USDT",
                side=OrderSide.BUY,
                amount=Decimal("0"),
            )

    def test_fill_notional(self) -> None:
        fill = make_fill()
        assert fill.notional_usd == Decimal("500")

    def test_fill_is_frozen(self) -> None:
        fill = make_fill()
        with pytest.raises(ValidationError):
            fill.price = Decimal("1")  # type: ignore[misc]


class TestPositionStatus:
    def test_terminal_statuses(self) -> None:
        assert PositionStatus.CLOSED.is_terminal
        assert PositionStatus.FAILED.is_terminal
        assert PositionStatus.ROLLED_BACK.is_terminal
        assert not PositionStatus.OPEN.is_terminal

    def test_active_statuses(self) -> None:
        for status in (PositionStatus.OPENING, PositionStatus.OPEN, PositionStatus.CLOSING):
            assert status.is_active
        for status in (PositionStatus.CLOSED, PositionStatus.FAILED, PositionStatus.ROLLED_BACK):
            assert not status.is_active

    def test_allowed_transitions(self) -> None:
        assert PositionStatus.OPENING.can_transition_to(PositionStatus.OPEN)
        assert PositionStatus.OPENING.can_transition_to(PositionStatus.ROLLED_BACK)
        assert PositionStatus.OPEN.can_transition_to(PositionStatus.CLOSING)
        assert PositionStatus.OPEN.can_transition_to(PositionStatus.CLOSED)
        assert PositionStatus.CLOSING.can_transition_to(PositionStatus.CLOSED)
        assert PositionStatus.CLOSING.can_transition_to(PositionStatus.OPEN)

    def test_forbidden_transitions(self) -> None:
        assert not PositionStatus.CLOSED.can_transition_to(PositionStatus.OPEN)
        assert not PositionStatus.OPENING.can_transition_to(PositionStatus.CLOSING)
        assert not PositionStatus.ROLLED_BACK.can_transition_to(PositionStatus.OPEN)
        assert not PositionStatus.OPEN.can_transition_to(PositionStatus.OPENING)


class TestNeutralPosition:
    def test_same_venue_rejected(self) -> None:
        with pytest.raises(ValidationError, match="venues must differ"):
            make_position(short_venue="hyperliquid")

    def test_open_requires_both_fills(self) -> None:
        with pytest.raises(ValidationError, match="both leg fills"):
            make_position(status=PositionStatus.OPEN)

    def test_happy_lifecycle(self) -> None:
        pos = make_position()
        assert pos.status is PositionStatus.OPENING
        assert pos.is_active

        opened = pos.opened(
            make_fill("hyperliquid", OrderSide.BUY), make_fill("binance", OrderSide.SELL), NOW
        )
        assert opened.status is PositionStatus.OPEN
        assert opened.opened_at == NOW

        closing = opened.closing()
        closed = closing.closed(Decimal("4.2"), "funding_compressed", NOW)
        assert closed.status is PositionStatus.CLOSED
        assert closed.realized_pnl_usd == Decimal("4.2")
        assert closed.close_reason == "funding_compressed"
        assert not closed.is_active

    def test_rollback_path(self) -> None:
        pos = make_position()
        rolled = pos.rolled_back("leg_b_failed", NOW, realized_pnl_usd=Decimal("-0.7"))
        assert rolled.status is PositionStatus.ROLLED_BACK
        assert rolled.close_reason == "leg_b_failed"
        assert rolled.realized_pnl_usd == Decimal("-0.7")

    def test_failed_path(self) -> None:
        pos = make_position()
        failed = pos.failed("leg_a_rejected", NOW)
        assert failed.status is PositionStatus.FAILED

    def test_close_failure_reverts_to_open(self) -> None:
        opened = make_position().opened(
            make_fill("hyperliquid", OrderSide.BUY), make_fill("binance", OrderSide.SELL), NOW
        )
        reopened = opened.closing().reopened()
        assert reopened.status is PositionStatus.OPEN

    def test_illegal_transition_raises(self) -> None:
        pos = make_position()
        with pytest.raises(ValueError, match="Illegal position transition"):
            pos.closing()  # OPENING -> CLOSING not allowed

    def test_immutability(self) -> None:
        pos = make_position()
        opened = pos.opened(
            make_fill("hyperliquid", OrderSide.BUY), make_fill("binance", OrderSide.SELL), NOW
        )
        assert pos.status is PositionStatus.OPENING  # original untouched
        assert opened is not pos

    def test_str(self) -> None:
        text = str(make_position())
        assert "BTC" in text
        assert "hyperliquid" in text
        assert "opening" in text


class TestFundingInfo:
    def test_rate_bps_per_day_8h(self) -> None:
        info = FundingInfo(
            venue="binance",
            symbol="BTC/USDT:USDT",
            rate=Decimal("0.0001"),
            interval_hours=Decimal("8"),
            mark_price=Decimal("50000"),
        )
        # 0.0001 * 3 intervals/day = 3 bps/day
        assert info.rate_bps_per_day == Decimal("3.0")

    def test_rate_bps_per_day_1h(self) -> None:
        info = FundingInfo(
            venue="hyperliquid",
            symbol="BTC/USDC:USDC",
            rate=Decimal("0.0001"),
            interval_hours=Decimal("1"),
            mark_price=Decimal("50000"),
        )
        assert info.rate_bps_per_day == Decimal("24.0")
