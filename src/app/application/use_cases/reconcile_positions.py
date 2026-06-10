from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import structlog
from app.application.interfaces.notifier import Notifier
from app.application.interfaces.trading_exchange import TradingExchange, TradingExchangeError
from app.domain.entities.order import OrderFill, OrderSide
from app.domain.entities.position import NeutralPosition
from app.domain.repositories.position_repository import PositionRepository
from app.domain.value_objects.market import ExchangePosition
from app.domain.value_objects.position_status import PositionStatus
from app.infrastructure.notifications.formatters import (
    format_reconcile_mismatch,
    format_rollback_failure,
)
from app.infrastructure.trading.symbol_mapper import to_ccxt_symbol

logger = structlog.get_logger(__name__)


class ReconcilePositionsUseCase:
    """Startup / periodic sync of persisted state against the venues.

    The DB is written before orders are sent, so after a crash it may claim
    exposure that doesn't exist (OPENING) or miss that exposure changed
    (OPEN/CLOSING). The venue is the source of truth: this use case inspects
    each active position's legs and repairs the record — closing any naked
    single leg it finds.
    """

    def __init__(
        self,
        exchanges: dict[str, TradingExchange],
        repository: PositionRepository,
        notifier: Notifier,
    ) -> None:
        self._exchanges = exchanges
        self._repository = repository
        self._notifier = notifier

    async def execute(self) -> None:
        active = await self._repository.get_active()
        logger.info("reconciliation_start", active_positions=len(active))
        for position in active:
            try:
                await self._reconcile(position)
            except TradingExchangeError as exc:
                logger.warning(
                    "reconcile_failed",
                    position_id=position.position_id,
                    error=str(exc),
                )

    async def _reconcile(self, position: NeutralPosition) -> None:
        long_exchange = self._exchanges.get(position.long_venue)
        short_exchange = self._exchanges.get(position.short_venue)
        if long_exchange is None or short_exchange is None:
            logger.warning(
                "venue_not_available_for_reconcile", position_id=position.position_id
            )
            return

        long_symbol = to_ccxt_symbol(position.symbol, position.long_venue)
        short_symbol = to_ccxt_symbol(position.symbol, position.short_venue)
        long_leg = await long_exchange.position(long_symbol)
        short_leg = await short_exchange.position(short_symbol)

        if position.status is PositionStatus.OPENING:
            await self._reconcile_opening(position, long_leg, short_leg)
        elif position.status is PositionStatus.OPEN:
            await self._reconcile_open(position, long_leg, short_leg)
        elif position.status is PositionStatus.CLOSING:
            await self._reconcile_closing(position, long_leg, short_leg)

    async def _reconcile_opening(
        self,
        position: NeutralPosition,
        long_leg: ExchangePosition | None,
        short_leg: ExchangePosition | None,
    ) -> None:
        now = datetime.now(UTC)
        if long_leg is None and short_leg is None:
            failed = position.failed("reconciled: no exposure found on venues", now)
            await self._repository.save(failed)
            logger.info("reconciled_opening_no_exposure", position_id=position.position_id)
            return

        if long_leg is not None and short_leg is not None:
            opened = position.opened(
                long_fill=self._synthetic_fill(position, long_leg, OrderSide.BUY),
                short_fill=self._synthetic_fill(position, short_leg, OrderSide.SELL),
                now=now,
            )
            await self._repository.save(opened)
            await self._notifier.send_html(
                format_reconcile_mismatch(
                    opened,
                    "Crashed mid-open but both legs are live on the venues — "
                    "recovered as OPEN (entry prices reconstructed from the venues).",
                )
            )
            return

        # Exactly one naked leg — close it now (same rule as open-rollback).
        await self._close_naked_leg(position, long_leg, short_leg)

    async def _reconcile_open(
        self,
        position: NeutralPosition,
        long_leg: ExchangePosition | None,
        short_leg: ExchangePosition | None,
    ) -> None:
        now = datetime.now(UTC)
        if long_leg is not None and short_leg is not None:
            return  # record matches reality
        if long_leg is None and short_leg is None:
            closed = position.closed(Decimal("0"), "closed_externally", now)
            await self._repository.save(closed)
            await self._notifier.send_html(
                format_reconcile_mismatch(
                    closed,
                    "Both legs are gone on the venues (closed externally or "
                    "liquidated). Marked CLOSED; realized PnL unknown.",
                )
            )
            return
        await self._close_naked_leg(position, long_leg, short_leg)

    async def _reconcile_closing(
        self,
        position: NeutralPosition,
        long_leg: ExchangePosition | None,
        short_leg: ExchangePosition | None,
    ) -> None:
        now = datetime.now(UTC)
        if long_leg is None and short_leg is None:
            closed = position.closed(Decimal("0"), "reconciled: close completed", now)
            await self._repository.save(closed)
            logger.info("reconciled_closing_done", position_id=position.position_id)
            return
        if long_leg is not None and short_leg is not None:
            reopened = position.reopened()
            await self._repository.save(reopened)
            logger.info(
                "reconciled_closing_reverted_to_open", position_id=position.position_id
            )
            return
        await self._close_naked_leg(position, long_leg, short_leg)

    async def _close_naked_leg(
        self,
        position: NeutralPosition,
        long_leg: ExchangePosition | None,
        short_leg: ExchangePosition | None,
    ) -> None:
        now = datetime.now(UTC)
        venue, side, live = (
            (position.long_venue, "long", long_leg)
            if long_leg is not None
            else (position.short_venue, "short", short_leg)
        )
        exchange = self._exchanges.get(venue)
        if exchange is None or live is None:
            return
        try:
            await exchange.close_position(
                to_ccxt_symbol(position.symbol, venue), side, live.amount
            )
        except TradingExchangeError as exc:
            logger.critical(
                "reconcile_naked_leg_close_failed",
                position_id=position.position_id,
                venue=venue,
                error=str(exc),
            )
            await self._notifier.send_html(format_rollback_failure(position, str(exc)))
            return

        if position.status is PositionStatus.OPENING:
            repaired = position.rolled_back(f"reconciled: naked {venue} leg closed", now)
        else:
            repaired = self._to_closed(position, f"reconciled: naked {venue} leg closed", now)
        await self._repository.save(repaired)
        await self._notifier.send_html(
            format_reconcile_mismatch(
                repaired,
                f"Found a single naked {side} leg on {venue} — emergency-closed it.",
            )
        )

    @staticmethod
    def _to_closed(position: NeutralPosition, reason: str, now: datetime) -> NeutralPosition:
        if position.status is PositionStatus.OPEN:
            position = position.closing()
        return position.closed(Decimal("0"), reason, now)

    def _synthetic_fill(
        self,
        position: NeutralPosition,
        live: ExchangePosition,
        side: OrderSide,
    ) -> OrderFill:
        return OrderFill(
            order_id=f"reconciled-{position.position_id[:8]}",
            venue=live.venue,
            symbol=live.symbol,
            side=side,
            amount=live.amount,
            price=live.entry_price,
            fee_usd=Decimal("0"),
            filled_at=datetime.now(UTC),
        )
