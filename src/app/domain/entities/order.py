from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field


class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"

    @property
    def opposite(self) -> OrderSide:
        return OrderSide.SELL if self is OrderSide.BUY else OrderSide.BUY


class OrderRequest(BaseModel):
    """Intent to place a market order on one venue (one leg of a position)."""

    model_config = {"frozen": True}

    venue: str
    symbol: str  # ccxt unified symbol, e.g. "BTC/USDT:USDT"
    side: OrderSide
    amount: Decimal = Field(gt=0, description="Base-asset quantity")
    reduce_only: bool = False


class OrderFill(BaseModel):
    """Result of an executed order — one filled leg."""

    model_config = {"frozen": True}

    order_id: str
    venue: str
    symbol: str
    side: OrderSide
    amount: Decimal = Field(gt=0)
    price: Decimal = Field(gt=0, description="Average fill price")
    fee_usd: Decimal = Decimal("0")
    filled_at: datetime

    @property
    def notional_usd(self) -> Decimal:
        return self.amount * self.price
