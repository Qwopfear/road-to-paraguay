from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import structlog
from app.application.interfaces.trading_exchange import TradingExchange, TradingExchangeError
from app.domain.entities.order import OrderFill, OrderRequest, OrderSide
from app.domain.value_objects.market import ExchangePosition, FundingInfo, MarketInfo

logger = structlog.get_logger(__name__)

_USD_COLLATERAL = ("USDT", "USDC", "USD")
_INTERVAL_HOURS = {"1h": 1, "2h": 2, "4h": 4, "8h": 8}


def _dec(value: Any, default: str = "0") -> Decimal:  # noqa: ANN401
    if value is None:
        return Decimal(default)
    return Decimal(str(value))


def _step_from_precision(value: Any) -> Decimal:  # noqa: ANN401
    """ccxt amount precision is either decimal places (int) or a tick size (float)."""
    if value is None:
        return Decimal("0")
    if isinstance(value, int):
        return Decimal(1).scaleb(-value)
    return Decimal(str(value))


class CcxtExchange(TradingExchange):
    """TradingExchange adapter over a ccxt async-support client.

    The client is injected fully configured (credentials, sandbox mode) by
    ExchangeFactory; this class only translates between the port's domain
    types and ccxt's dict-shaped responses.
    """

    def __init__(self, name: str, client: Any) -> None:  # noqa: ANN401
        self._name = name.lower()
        self._client = client
        self._markets_loaded = False

    @property
    def name(self) -> str:
        return self._name

    async def _ensure_markets(self) -> None:
        if not self._markets_loaded:
            await self._client.load_markets()
            self._markets_loaded = True

    async def market_info(self, symbol: str) -> MarketInfo:
        try:
            await self._ensure_markets()
            market = self._client.market(symbol)
            ticker = await self._client.fetch_ticker(symbol)
        except TradingExchangeError:
            raise
        except Exception as exc:
            raise TradingExchangeError(
                f"{self._name}: market_info({symbol}) failed: {exc}"
            ) from exc

        price = _dec(ticker.get("last") or ticker.get("close"))
        if price <= 0:
            raise TradingExchangeError(f"{self._name}: no price for {symbol}")
        limits = market.get("limits", {})
        leverage_max = _dec((limits.get("leverage") or {}).get("max"), "1")
        return MarketInfo(
            venue=self._name,
            symbol=symbol,
            price=price,
            min_notional_usd=_dec((limits.get("cost") or {}).get("min")),
            min_amount=_dec((limits.get("amount") or {}).get("min")),
            amount_step=_step_from_precision((market.get("precision") or {}).get("amount")),
            max_leverage=leverage_max if leverage_max >= 1 else Decimal("1"),
        )

    async def funding_info(self, symbol: str) -> FundingInfo:
        try:
            await self._ensure_markets()
            data = await self._client.fetch_funding_rate(symbol)
        except Exception as exc:
            raise TradingExchangeError(
                f"{self._name}: funding_info({symbol}) failed: {exc}"
            ) from exc

        interval = _INTERVAL_HOURS.get(str(data.get("interval")), 8)
        mark = _dec(data.get("markPrice") or data.get("indexPrice"))
        if mark <= 0:
            ticker = await self._client.fetch_ticker(symbol)
            mark = _dec(ticker.get("last") or ticker.get("close"), "1")
        return FundingInfo(
            venue=self._name,
            symbol=symbol,
            rate=_dec(data.get("fundingRate")),
            interval_hours=Decimal(interval),
            mark_price=mark,
        )

    async def balance_usd(self) -> Decimal:
        try:
            balance = await self._client.fetch_balance()
        except Exception as exc:
            raise TradingExchangeError(f"{self._name}: fetch_balance failed: {exc}") from exc
        free = balance.get("free", {})
        return sum((_dec(free.get(ccy)) for ccy in _USD_COLLATERAL), Decimal("0"))

    async def place_market_order(self, request: OrderRequest) -> OrderFill:
        params: dict[str, Any] = {}
        if request.reduce_only:
            params["reduceOnly"] = True
        try:
            await self._ensure_markets()
            order = await self._client.create_order(
                request.symbol,
                "market",
                request.side.value,
                float(request.amount),
                None,
                params,
            )
            order = await self._refresh_order(order, request.symbol)
        except TradingExchangeError:
            raise
        except Exception as exc:
            raise TradingExchangeError(
                f"{self._name}: order {request.side.value} {request.amount} "
                f"{request.symbol} failed: {exc}"
            ) from exc

        filled = _dec(order.get("filled"))
        price = _dec(order.get("average") or order.get("price"))
        if filled <= 0 or price <= 0:
            raise TradingExchangeError(
                f"{self._name}: order {order.get('id')} reported no fill"
            )
        logger.info(
            "order_filled",
            venue=self._name,
            symbol=request.symbol,
            side=request.side.value,
            amount=str(filled),
            price=str(price),
        )
        return OrderFill(
            order_id=str(order.get("id")),
            venue=self._name,
            symbol=request.symbol,
            side=request.side,
            amount=filled,
            price=price,
            fee_usd=self._fee_usd(order),
            filled_at=datetime.now(UTC),
        )

    async def _refresh_order(self, order: dict[str, Any], symbol: str) -> dict[str, Any]:
        """Some venues return a stub from create_order — re-fetch for fill data."""
        if _dec(order.get("filled")) > 0 and order.get("average") is not None:
            return order
        order_id = order.get("id")
        if not order_id:
            return order
        try:
            return await self._client.fetch_order(order_id, symbol)
        except Exception:  # noqa: BLE001 — keep the original response on lookup failure
            return order

    @staticmethod
    def _fee_usd(order: dict[str, Any]) -> Decimal:
        fee = order.get("fee") or {}
        cost = _dec(fee.get("cost"))
        if cost > 0:
            return cost
        return sum((_dec((f or {}).get("cost")) for f in order.get("fees") or []), Decimal("0"))

    async def position(self, symbol: str) -> ExchangePosition | None:
        try:
            await self._ensure_markets()
            positions = await self._client.fetch_positions([symbol])
        except Exception as exc:
            raise TradingExchangeError(f"{self._name}: fetch_positions failed: {exc}") from exc

        for pos in positions:
            amount = _dec(pos.get("contracts") or pos.get("contractSize"))
            if pos.get("symbol") == symbol and amount > 0:
                entry = _dec(pos.get("entryPrice"), "1")
                mark = _dec(pos.get("markPrice"))
                return ExchangePosition(
                    venue=self._name,
                    symbol=symbol,
                    side=str(pos.get("side") or "long"),
                    amount=amount,
                    entry_price=entry if entry > 0 else Decimal("1"),
                    mark_price=mark if mark > 0 else entry,
                    unrealized_pnl_usd=_dec(pos.get("unrealizedPnl")),
                )
        return None

    async def close_position(self, symbol: str, side: str, amount: Decimal) -> OrderFill:
        close_side = OrderSide.SELL if side == "long" else OrderSide.BUY
        return await self.place_market_order(
            OrderRequest(
                venue=self._name,
                symbol=symbol,
                side=close_side,
                amount=amount,
                reduce_only=True,
            )
        )

    async def close(self) -> None:
        await self._client.close()
