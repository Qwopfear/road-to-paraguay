"""Unit tests for the simulated PaperExchange."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.application.interfaces.trading_exchange import TradingExchangeError
from app.domain.entities.order import OrderRequest, OrderSide
from app.infrastructure.trading.paper_exchange import PaperExchange

SYMBOL = "BTC/USDT:USDT"


def make_exchange() -> PaperExchange:
    exchange = PaperExchange("binance", fee_bps=Decimal("10"))
    exchange.set_price(SYMBOL, Decimal("50000"))
    return exchange


def buy(amount: str = "0.01", reduce_only: bool = False) -> OrderRequest:
    return OrderRequest(
        venue="binance",
        symbol=SYMBOL,
        side=OrderSide.BUY,
        amount=Decimal(amount),
        reduce_only=reduce_only,
    )


class TestPaperTrading:
    async def test_market_data_from_seeds(self) -> None:
        exchange = make_exchange()
        exchange.set_funding_rate(SYMBOL, Decimal("0.0002"), Decimal("4"))
        info = await exchange.market_info(SYMBOL)
        funding = await exchange.funding_info(SYMBOL)
        assert info.price == Decimal("50000")
        assert funding.rate == Decimal("0.0002")
        assert funding.interval_hours == Decimal("4")

    async def test_fill_charges_fee(self) -> None:
        exchange = make_exchange()
        fill = await exchange.place_market_order(buy())
        # 0.01 * 50000 = 500 notional, 10 bps fee = $0.5
        assert fill.price == Decimal("50000")
        assert fill.fee_usd == Decimal("0.5")
        assert await exchange.balance_usd() == Decimal("9999.5")

    async def test_open_then_query_position(self) -> None:
        exchange = make_exchange()
        await exchange.place_market_order(buy())
        exchange.set_price(SYMBOL, Decimal("51000"))
        pos = await exchange.position(SYMBOL)
        assert pos is not None
        assert pos.side == "long"
        assert pos.unrealized_pnl_usd == Decimal("10")  # (51000-50000)*0.01

    async def test_close_realizes_pnl(self) -> None:
        exchange = make_exchange()
        await exchange.place_market_order(buy())
        exchange.set_price(SYMBOL, Decimal("51000"))
        await exchange.close_position(SYMBOL, "long", Decimal("0.01"))
        assert await exchange.position(SYMBOL) is None
        # +10 profit, fees: 0.5 (open) + 0.51 (close at 51000)
        assert await exchange.balance_usd() == Decimal("10008.99")

    async def test_short_position_pnl_sign(self) -> None:
        exchange = make_exchange()
        await exchange.place_market_order(
            OrderRequest(
                venue="binance", symbol=SYMBOL, side=OrderSide.SELL, amount=Decimal("0.01")
            )
        )
        exchange.set_price(SYMBOL, Decimal("51000"))
        pos = await exchange.position(SYMBOL)
        assert pos is not None
        assert pos.side == "short"
        assert pos.unrealized_pnl_usd == Decimal("-10")

    async def test_increase_averages_entry(self) -> None:
        exchange = make_exchange()
        await exchange.place_market_order(buy())
        exchange.set_price(SYMBOL, Decimal("52000"))
        await exchange.place_market_order(buy())
        pos = await exchange.position(SYMBOL)
        assert pos is not None
        assert pos.amount == Decimal("0.02")
        assert pos.entry_price == Decimal("51000")

    async def test_reduce_only_without_position_rejected(self) -> None:
        exchange = make_exchange()
        with pytest.raises(TradingExchangeError, match="no open position"):
            await exchange.place_market_order(buy(reduce_only=True))

    async def test_data_source_delegation(self) -> None:
        source = make_exchange()
        source.set_funding_rate(SYMBOL, Decimal("-0.0001"))
        exchange = PaperExchange("hyperliquid", data_source=source)
        info = await exchange.market_info(SYMBOL)
        funding = await exchange.funding_info(SYMBOL)
        assert info.venue == "hyperliquid"  # rebranded to the paper venue
        assert info.price == Decimal("50000")
        assert funding.rate == Decimal("-0.0001")
