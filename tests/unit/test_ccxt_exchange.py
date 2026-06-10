"""Unit tests for the CcxtExchange adapter against a fake ccxt client."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from app.application.interfaces.trading_exchange import TradingExchangeError
from app.domain.entities.order import OrderRequest, OrderSide
from app.infrastructure.trading.ccxt_exchange import CcxtExchange

SYMBOL = "BTC/USDT:USDT"


class FakeCcxtClient:
    """Minimal stand-in for a ccxt async client."""

    def __init__(self) -> None:
        self.markets = {
            SYMBOL: {
                "symbol": SYMBOL,
                "precision": {"amount": 0.001},
                "limits": {
                    "cost": {"min": 5},
                    "amount": {"min": 0.001},
                    "leverage": {"max": 50},
                },
            }
        }
        self.ticker: dict[str, Any] = {"last": 50000.0}
        self.funding: dict[str, Any] = {
            "fundingRate": 0.0001,
            "interval": "8h",
            "markPrice": 50000.0,
        }
        self.balance: dict[str, Any] = {"free": {"USDT": 900.0, "USDC": 100.0, "BTC": 1.0}}
        self.order_response: dict[str, Any] = {
            "id": "42",
            "filled": 0.008,
            "average": 50010.0,
            "fee": {"cost": 0.2, "currency": "USDT"},
        }
        self.fetched_order: dict[str, Any] | None = None
        self.positions: list[dict[str, Any]] = []
        self.create_order_calls: list[tuple[Any, ...]] = []
        self.load_markets_calls = 0
        self.closed = False

    async def load_markets(self) -> dict[str, Any]:
        self.load_markets_calls += 1
        return self.markets

    def market(self, symbol: str) -> dict[str, Any]:
        return self.markets[symbol]

    async def fetch_ticker(self, symbol: str) -> dict[str, Any]:
        return self.ticker

    async def fetch_funding_rate(self, symbol: str) -> dict[str, Any]:
        return self.funding

    async def fetch_balance(self) -> dict[str, Any]:
        return self.balance

    async def create_order(self, *args: Any) -> dict[str, Any]:
        self.create_order_calls.append(args)
        return self.order_response

    async def fetch_order(self, order_id: str, symbol: str) -> dict[str, Any]:
        if self.fetched_order is None:
            raise RuntimeError("no such order")
        return self.fetched_order

    async def fetch_positions(self, symbols: list[str]) -> list[dict[str, Any]]:
        return self.positions

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def client() -> FakeCcxtClient:
    return FakeCcxtClient()


@pytest.fixture
def exchange(client: FakeCcxtClient) -> CcxtExchange:
    return CcxtExchange("Binance", client)


class TestMarketInfo:
    async def test_parses_constraints(self, exchange: CcxtExchange) -> None:
        info = await exchange.market_info(SYMBOL)
        assert info.venue == "binance"
        assert info.price == Decimal("50000.0")
        assert info.min_notional_usd == Decimal("5")
        assert info.min_amount == Decimal("0.001")
        assert info.amount_step == Decimal("0.001")
        assert info.max_leverage == Decimal("50")

    async def test_integer_precision_means_decimal_places(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        client.markets[SYMBOL]["precision"]["amount"] = 3
        info = await exchange.market_info(SYMBOL)
        assert info.amount_step == Decimal("0.001")

    async def test_markets_loaded_once(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        await exchange.market_info(SYMBOL)
        await exchange.market_info(SYMBOL)
        assert client.load_markets_calls == 1

    async def test_missing_price_raises(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        client.ticker = {"last": None}
        with pytest.raises(TradingExchangeError, match="no price"):
            await exchange.market_info(SYMBOL)


class TestFundingInfo:
    async def test_parses_funding(self, exchange: CcxtExchange) -> None:
        info = await exchange.funding_info(SYMBOL)
        assert info.rate == Decimal("0.0001")
        assert info.interval_hours == Decimal("8")
        assert info.mark_price == Decimal("50000.0")

    async def test_unknown_interval_defaults_to_8h(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        client.funding["interval"] = None
        info = await exchange.funding_info(SYMBOL)
        assert info.interval_hours == Decimal("8")

    async def test_error_wrapped(self, exchange: CcxtExchange, client: FakeCcxtClient) -> None:
        async def boom(symbol: str) -> dict[str, Any]:
            raise RuntimeError("offline")

        client.fetch_funding_rate = boom  # type: ignore[method-assign]
        with pytest.raises(TradingExchangeError, match="funding_info"):
            await exchange.funding_info(SYMBOL)


class TestBalance:
    async def test_sums_usd_collateral_only(self, exchange: CcxtExchange) -> None:
        assert await exchange.balance_usd() == Decimal("1000.0")


class TestPlaceMarketOrder:
    def _request(self, reduce_only: bool = False) -> OrderRequest:
        return OrderRequest(
            venue="binance",
            symbol=SYMBOL,
            side=OrderSide.BUY,
            amount=Decimal("0.008"),
            reduce_only=reduce_only,
        )

    async def test_happy_fill(self, exchange: CcxtExchange) -> None:
        fill = await exchange.place_market_order(self._request())
        assert fill.order_id == "42"
        assert fill.amount == Decimal("0.008")
        assert fill.price == Decimal("50010.0")
        assert fill.fee_usd == Decimal("0.2")

    async def test_reduce_only_param_passed(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        await exchange.place_market_order(self._request(reduce_only=True))
        *_, params = client.create_order_calls[0]
        assert params == {"reduceOnly": True}

    async def test_stub_response_refetched(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        client.order_response = {"id": "42", "filled": 0, "average": None}
        client.fetched_order = {"id": "42", "filled": 0.008, "average": 50000.0}
        fill = await exchange.place_market_order(self._request())
        assert fill.amount == Decimal("0.008")

    async def test_no_fill_raises(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        client.order_response = {"id": "42", "filled": 0, "average": None}
        client.fetched_order = {"id": "42", "filled": 0, "average": None}
        with pytest.raises(TradingExchangeError, match="no fill"):
            await exchange.place_market_order(self._request())

    async def test_rejection_wrapped(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        async def reject(*args: Any) -> dict[str, Any]:
            raise RuntimeError("insufficient margin")

        client.create_order = reject  # type: ignore[method-assign]
        with pytest.raises(TradingExchangeError, match="insufficient margin"):
            await exchange.place_market_order(self._request())

    async def test_fees_list_fallback(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        client.order_response = {
            "id": "42",
            "filled": 0.008,
            "average": 50000.0,
            "fee": None,
            "fees": [{"cost": 0.1}, {"cost": 0.05}],
        }
        fill = await exchange.place_market_order(self._request())
        assert fill.fee_usd == Decimal("0.15")


class TestPositions:
    async def test_no_position_returns_none(self, exchange: CcxtExchange) -> None:
        assert await exchange.position(SYMBOL) is None

    async def test_parses_live_position(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        client.positions = [
            {
                "symbol": SYMBOL,
                "side": "short",
                "contracts": 0.008,
                "entryPrice": 50000.0,
                "markPrice": 49500.0,
                "unrealizedPnl": 4.0,
            }
        ]
        pos = await exchange.position(SYMBOL)
        assert pos is not None
        assert pos.side == "short"
        assert pos.amount == Decimal("0.008")
        assert pos.unrealized_pnl_usd == Decimal("4.0")

    async def test_zero_contract_position_ignored(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        client.positions = [{"symbol": SYMBOL, "side": "long", "contracts": 0}]
        assert await exchange.position(SYMBOL) is None


class TestClosePosition:
    async def test_close_long_sells_reduce_only(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        fill = await exchange.close_position(SYMBOL, "long", Decimal("0.008"))
        symbol, order_type, side, amount, _, params = client.create_order_calls[0]
        assert (symbol, order_type, side) == (SYMBOL, "market", "sell")
        assert params == {"reduceOnly": True}
        assert fill.side is OrderSide.SELL

    async def test_close_short_buys(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        await exchange.close_position(SYMBOL, "short", Decimal("0.008"))
        assert client.create_order_calls[0][2] == "buy"


class TestClose:
    async def test_releases_client(
        self, exchange: CcxtExchange, client: FakeCcxtClient
    ) -> None:
        await exchange.close()
        assert client.closed
