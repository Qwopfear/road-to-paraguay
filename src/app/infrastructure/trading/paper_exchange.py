from __future__ import annotations

import itertools
from datetime import UTC, datetime
from decimal import Decimal

import structlog
from app.application.interfaces.trading_exchange import TradingExchange, TradingExchangeError
from app.domain.entities.order import OrderFill, OrderRequest, OrderSide
from app.domain.value_objects.market import ExchangePosition, FundingInfo, MarketInfo

logger = structlog.get_logger(__name__)


class _PaperPosition:
    def __init__(self, side: str, amount: Decimal, entry_price: Decimal) -> None:
        self.side = side
        self.amount = amount
        self.entry_price = entry_price


class PaperExchange(TradingExchange):
    """Simulated venue for EXECUTION_MODE=paper — full pipeline, zero risk.

    Market data comes from an optional read-only *data_source* (a public ccxt
    adapter needing no credentials); without one, prices/funding fall back to
    values seeded via set_price / set_funding_rate (used by tests). Orders fill
    instantly and entirely at the current price, charging *fee_bps*.
    """

    def __init__(
        self,
        name: str,
        data_source: TradingExchange | None = None,
        starting_balance_usd: Decimal = Decimal("10000"),
        fee_bps: Decimal = Decimal("5"),
    ) -> None:
        self._name = name.lower()
        self._data = data_source
        self._balance = starting_balance_usd
        self._fee_bps = fee_bps
        self._prices: dict[str, Decimal] = {}
        self._funding: dict[str, tuple[Decimal, Decimal]] = {}  # rate, interval_hours
        self._positions: dict[str, _PaperPosition] = {}
        self._order_seq = itertools.count(1)

    @property
    def name(self) -> str:
        return self._name

    # ─── Test/seed hooks ───────────────────────────────────────────────────────
    def set_price(self, symbol: str, price: Decimal) -> None:
        self._prices[symbol] = price

    def set_funding_rate(
        self, symbol: str, rate: Decimal, interval_hours: Decimal = Decimal("8")
    ) -> None:
        self._funding[symbol] = (rate, interval_hours)

    # ─── Market data ───────────────────────────────────────────────────────────
    async def market_info(self, symbol: str) -> MarketInfo:
        if self._data is not None:
            real = await self._data.market_info(symbol)
            return real.model_copy(update={"venue": self._name})
        return MarketInfo(
            venue=self._name,
            symbol=symbol,
            price=self._price(symbol),
            max_leverage=Decimal("20"),
        )

    async def funding_info(self, symbol: str) -> FundingInfo:
        if self._data is not None:
            real = await self._data.funding_info(symbol)
            return real.model_copy(update={"venue": self._name})
        rate, interval = self._funding.get(symbol, (Decimal("0.0001"), Decimal("8")))
        return FundingInfo(
            venue=self._name,
            symbol=symbol,
            rate=rate,
            interval_hours=interval,
            mark_price=self._price(symbol),
        )

    async def balance_usd(self) -> Decimal:
        return self._balance

    # ─── Trading ───────────────────────────────────────────────────────────────
    async def place_market_order(self, request: OrderRequest) -> OrderFill:
        price = await self._mark(request.symbol)
        notional = request.amount * price
        fee = notional * self._fee_bps / Decimal("10000")
        self._apply_fill(request, price)
        self._balance -= fee
        fill = OrderFill(
            order_id=f"paper-{self._name}-{next(self._order_seq)}",
            venue=self._name,
            symbol=request.symbol,
            side=request.side,
            amount=request.amount,
            price=price,
            fee_usd=fee,
            filled_at=datetime.now(UTC),
        )
        logger.info(
            "paper_order_filled",
            venue=self._name,
            symbol=request.symbol,
            side=request.side.value,
            amount=str(request.amount),
            price=str(price),
        )
        return fill

    async def position(self, symbol: str) -> ExchangePosition | None:
        pos = self._positions.get(symbol)
        if pos is None or pos.amount <= 0:
            return None
        mark = await self._mark(symbol)
        direction = Decimal("1") if pos.side == "long" else Decimal("-1")
        return ExchangePosition(
            venue=self._name,
            symbol=symbol,
            side=pos.side,
            amount=pos.amount,
            entry_price=pos.entry_price,
            mark_price=mark,
            unrealized_pnl_usd=(mark - pos.entry_price) * pos.amount * direction,
        )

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
        if self._data is not None:
            await self._data.close()

    # ─── Internals ─────────────────────────────────────────────────────────────
    def _price(self, symbol: str) -> Decimal:
        return self._prices.get(symbol, Decimal("100"))

    async def _mark(self, symbol: str) -> Decimal:
        if self._data is not None:
            info = await self._data.market_info(symbol)
            return info.price
        return self._price(symbol)

    def _apply_fill(self, request: OrderRequest, price: Decimal) -> None:
        existing = self._positions.get(request.symbol)
        opening_side = "long" if request.side is OrderSide.BUY else "short"

        if existing is None:
            if request.reduce_only:
                raise TradingExchangeError(
                    f"{self._name}: reduce-only order with no open position"
                )
            self._positions[request.symbol] = _PaperPosition(
                opening_side, request.amount, price
            )
            return

        if opening_side == existing.side:
            # Increase: weighted-average entry.
            total = existing.amount + request.amount
            existing.entry_price = (
                existing.entry_price * existing.amount + price * request.amount
            ) / total
            existing.amount = total
            return

        # Opposite side: realize PnL on the reduced quantity.
        reduced = min(existing.amount, request.amount)
        direction = Decimal("1") if existing.side == "long" else Decimal("-1")
        self._balance += (price - existing.entry_price) * reduced * direction
        existing.amount -= reduced
        if existing.amount <= 0:
            del self._positions[request.symbol]
