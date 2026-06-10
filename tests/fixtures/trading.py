"""Shared fakes for execution-layer tests."""
from __future__ import annotations

import itertools
from datetime import datetime, timezone
from decimal import Decimal

from app.application.interfaces.notifier import Notifier
from app.application.interfaces.trading_exchange import TradingExchange, TradingExchangeError
from app.domain.entities.alert import Alert
from app.domain.entities.order import OrderFill, OrderRequest, OrderSide
from app.domain.entities.position import NeutralPosition
from app.domain.repositories.position_repository import PositionRepository
from app.domain.value_objects.market import ExchangePosition, FundingInfo, MarketInfo
from app.domain.value_objects.position_status import PositionStatus


class FakeTradingExchange(TradingExchange):
    """Deterministic in-memory venue for use-case tests."""

    def __init__(
        self,
        name: str,
        price: str = "50000",
        funding_rate: str = "0.0001",
        interval_hours: str = "8",
        call_log: list[tuple[str, str]] | None = None,
    ) -> None:
        self._name = name.lower()
        self.price = Decimal(price)
        self.funding_rate = Decimal(funding_rate)
        self.interval_hours = Decimal(interval_hours)
        self.fail_orders = False
        self.fail_close = False
        self.fail_market_data = False
        self.orders: list[OrderRequest] = []
        self.closes: list[tuple[str, str, Decimal]] = []
        self.live_position: ExchangePosition | None = None
        self.call_log = call_log if call_log is not None else []
        self._seq = itertools.count(1)

    @property
    def name(self) -> str:
        return self._name

    async def market_info(self, symbol: str) -> MarketInfo:
        if self.fail_market_data:
            raise TradingExchangeError(f"{self._name}: market data down")
        return MarketInfo(
            venue=self._name,
            symbol=symbol,
            price=self.price,
            min_notional_usd=Decimal("5"),
            min_amount=Decimal("0"),
            amount_step=Decimal("0.001"),
            max_leverage=Decimal("20"),
        )

    async def funding_info(self, symbol: str) -> FundingInfo:
        if self.fail_market_data:
            raise TradingExchangeError(f"{self._name}: market data down")
        return FundingInfo(
            venue=self._name,
            symbol=symbol,
            rate=self.funding_rate,
            interval_hours=self.interval_hours,
            mark_price=self.price,
        )

    async def balance_usd(self) -> Decimal:
        return Decimal("10000")

    async def place_market_order(self, request: OrderRequest) -> OrderFill:
        self.call_log.append((self._name, f"order:{request.side.value}"))
        if self.fail_orders:
            raise TradingExchangeError(f"{self._name}: order rejected")
        self.orders.append(request)
        return OrderFill(
            order_id=f"{self._name}-{next(self._seq)}",
            venue=self._name,
            symbol=request.symbol,
            side=request.side,
            amount=request.amount,
            price=self.price,
            fee_usd=Decimal("0"),
            filled_at=datetime.now(timezone.utc),
        )

    async def position(self, symbol: str) -> ExchangePosition | None:
        if self.fail_market_data:
            raise TradingExchangeError(f"{self._name}: market data down")
        return self.live_position

    async def close_position(self, symbol: str, side: str, amount: Decimal) -> OrderFill:
        self.call_log.append((self._name, "close"))
        if self.fail_close:
            raise TradingExchangeError(f"{self._name}: close rejected")
        self.closes.append((symbol, side, amount))
        close_side = OrderSide.SELL if side == "long" else OrderSide.BUY
        return OrderFill(
            order_id=f"{self._name}-close-{next(self._seq)}",
            venue=self._name,
            symbol=symbol,
            side=close_side,
            amount=amount,
            price=self.price,
            fee_usd=Decimal("0"),
            filled_at=datetime.now(timezone.utc),
        )

    async def close(self) -> None:
        return None


class InMemoryPositionRepository(PositionRepository):
    def __init__(self) -> None:
        self.positions: dict[str, NeutralPosition] = {}

    async def save(self, position: NeutralPosition) -> None:
        self.positions[position.position_id] = position

    async def get(self, position_id: str) -> NeutralPosition | None:
        return self.positions.get(position_id)

    async def get_by_status(self, *statuses: PositionStatus) -> list[NeutralPosition]:
        return [p for p in self.positions.values() if p.status in statuses]

    async def get_active(self) -> list[NeutralPosition]:
        return [p for p in self.positions.values() if p.is_active]

    async def get_all(self) -> list[NeutralPosition]:
        return list(self.positions.values())


class RecordingNotifier(Notifier):
    def __init__(self) -> None:
        self.html_messages: list[str] = []
        self.text_messages: list[str] = []

    async def send(self, alert: Alert) -> None:
        return None

    async def send_batch(self, alerts: list[Alert]) -> None:
        return None

    async def send_text(self, text: str) -> None:
        self.text_messages.append(text)

    async def send_html(self, html: str) -> None:
        self.html_messages.append(html)

    async def health_check(self) -> bool:
        return True
