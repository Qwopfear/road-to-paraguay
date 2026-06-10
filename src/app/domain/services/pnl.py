from __future__ import annotations

from decimal import Decimal

from app.domain.entities.order import OrderFill, OrderSide


def leg_pnl(entry: OrderFill, close: OrderFill) -> Decimal:
    """Realized price PnL of one leg, net of both fills' fees.

    Funding payments accrue directly to the account balance and are not
    visible through fills, so this is price PnL only.
    """
    direction = Decimal("1") if entry.side is OrderSide.BUY else Decimal("-1")
    quantity = min(entry.amount, close.amount)
    return (close.price - entry.price) * quantity * direction - entry.fee_usd - close.fee_usd
