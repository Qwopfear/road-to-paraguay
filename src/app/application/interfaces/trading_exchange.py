from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal

from app.domain.entities.order import OrderFill, OrderRequest
from app.domain.value_objects.market import ExchangePosition, FundingInfo, MarketInfo


class TradingExchangeError(Exception):
    """Raised by adapters for any venue-side failure (order rejected, network, …)."""


class TradingExchange(ABC):
    """Port for placing and managing perpetual orders on one venue.

    Use cases depend only on this interface — never on ccxt directly
    (same dependency-inversion rule as FundingProvider).
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Venue name, lowercase (e.g. 'binance')."""
        ...

    @abstractmethod
    async def market_info(self, symbol: str) -> MarketInfo:
        """Trading constraints + current price for a ccxt unified symbol."""
        ...

    @abstractmethod
    async def funding_info(self, symbol: str) -> FundingInfo:
        """Live funding rate snapshot for a ccxt unified symbol."""
        ...

    @abstractmethod
    async def balance_usd(self) -> Decimal:
        """Free collateral in USD(-equivalent) on the derivatives account."""
        ...

    @abstractmethod
    async def place_market_order(self, request: OrderRequest) -> OrderFill:
        """Place a market order; returns the fill or raises TradingExchangeError."""
        ...

    @abstractmethod
    async def position(self, symbol: str) -> ExchangePosition | None:
        """Live position for symbol as the venue reports it (None if flat)."""
        ...

    @abstractmethod
    async def close_position(self, symbol: str, side: str, amount: Decimal) -> OrderFill:
        """Market-close *amount* of an existing 'long'/'short' position (reduce-only)."""
        ...

    @abstractmethod
    async def close(self) -> None:
        """Release underlying network resources."""
        ...
