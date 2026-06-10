from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import structlog
from app.application.interfaces.notifier import Notifier
from app.application.interfaces.trading_exchange import TradingExchange, TradingExchangeError
from app.domain.entities.position import NeutralPosition
from app.domain.repositories.position_repository import PositionRepository
from app.domain.services.exit_policy import ExitPolicy
from app.domain.services.pnl import leg_pnl
from app.domain.services.venue_priority import liquidity_rank
from app.domain.value_objects.market import ExchangePosition
from app.domain.value_objects.position_status import PositionStatus
from app.infrastructure.notifications.formatters import (
    format_position_closed,
    format_reconcile_mismatch,
)
from app.infrastructure.trading.symbol_mapper import to_ccxt_symbol

logger = structlog.get_logger(__name__)


class ManagePositionsUseCase:
    """Monitors OPEN positions: applies the exit policy and executes closes.

    Also reacts to external changes spotted mid-monitoring (a leg liquidated
    or closed manually on the venue): the surviving leg is emergency-closed
    so exposure never stays directional.
    """

    def __init__(
        self,
        exchanges: dict[str, TradingExchange],
        repository: PositionRepository,
        exit_policy: ExitPolicy,
        notifier: Notifier,
    ) -> None:
        self._exchanges = exchanges
        self._repository = repository
        self._exit_policy = exit_policy
        self._notifier = notifier

    async def execute(self) -> None:
        for position in await self._repository.get_by_status(PositionStatus.OPEN):
            try:
                await self._check(position)
            except TradingExchangeError as exc:
                logger.warning(
                    "position_check_failed",
                    position_id=position.position_id,
                    error=str(exc),
                )

    async def close_position(self, position_id: str, reason: str) -> NeutralPosition | None:
        """Force-close one OPEN position (Telegram /close)."""
        position = await self._repository.get(position_id)
        if position is None or position.status is not PositionStatus.OPEN:
            return None
        return await self._close(position, reason)

    async def _check(self, position: NeutralPosition) -> None:
        venues = self._venues(position)
        if venues is None:
            return
        long_exchange, short_exchange = venues
        long_symbol = to_ccxt_symbol(position.symbol, position.long_venue)
        short_symbol = to_ccxt_symbol(position.symbol, position.short_venue)

        long_leg = await long_exchange.position(long_symbol)
        short_leg = await short_exchange.position(short_symbol)
        if long_leg is None or short_leg is None:
            await self._handle_external_change(position, long_leg, short_leg)
            return

        long_funding = await long_exchange.funding_info(long_symbol)
        short_funding = await short_exchange.funding_info(short_symbol)
        decision = self._exit_policy.evaluate(
            position, long_funding, short_funding, long_leg, short_leg
        )
        logger.debug(
            "position_evaluated",
            position_id=position.position_id,
            should_close=decision.should_close,
            net_funding_bps_per_day=str(decision.net_funding_bps_per_day),
            unrealized_pnl_usd=str(decision.unrealized_pnl_usd),
        )
        if decision.should_close:
            await self._close(position, decision.reason or "exit_policy")

    async def _close(self, position: NeutralPosition, reason: str) -> NeutralPosition | None:
        closing = position.closing()
        await self._repository.save(closing)

        # Reverse order vs open: most liquid leg first.
        legs = sorted(
            [
                (position.long_venue, "long", position.long_fill),
                (position.short_venue, "short", position.short_fill),
            ],
            key=lambda leg: liquidity_rank(leg[0]),
            reverse=True,
        )
        realized = Decimal("0")
        closed_count = 0
        for venue, side, entry_fill in legs:
            exchange = self._exchanges.get(venue)
            if exchange is None or entry_fill is None:
                continue
            symbol = to_ccxt_symbol(position.symbol, venue)
            try:
                close_fill = await exchange.close_position(symbol, side, entry_fill.amount)
            except TradingExchangeError as exc:
                await self._handle_close_failure(closing, venue, str(exc), closed_count)
                return None
            realized += leg_pnl(entry_fill, close_fill)
            closed_count += 1

        closed = closing.closed(realized, reason, datetime.now(UTC))
        await self._repository.save(closed)
        await self._notifier.send_html(format_position_closed(closed))
        logger.info(
            "position_closed",
            position_id=closed.position_id,
            reason=reason,
            realized_pnl_usd=str(realized),
        )
        return closed

    async def _handle_close_failure(
        self,
        closing: NeutralPosition,
        venue: str,
        error: str,
        closed_count: int,
    ) -> None:
        if closed_count == 0:
            # Nothing closed yet — revert to OPEN, retry next cycle.
            reopened = closing.reopened()
            await self._repository.save(reopened)
            logger.warning(
                "close_failed_will_retry",
                position_id=closing.position_id,
                venue=venue,
                error=error,
            )
            return None
        # One leg already closed — exposure is now directional. Stay CLOSING so
        # the next monitor cycle / reconciliation retries the remaining leg.
        logger.critical(
            "close_partial_naked_exposure",
            position_id=closing.position_id,
            venue=venue,
            error=error,
        )
        await self._notifier.send_html(
            format_reconcile_mismatch(
                closing,
                f"PARTIAL CLOSE: one leg closed, {venue} close failed ({error}). "
                f"Exposure is directional — retrying next cycle; intervene if it persists.",
            )
        )
        return None

    async def _handle_external_change(
        self,
        position: NeutralPosition,
        long_leg: ExchangePosition | None,
        short_leg: ExchangePosition | None,
    ) -> None:
        now = datetime.now(UTC)
        if long_leg is None and short_leg is None:
            closed = position.closed(Decimal("0"), "closed_externally", now)
            await self._repository.save(closed)
            await self._notifier.send_html(
                format_reconcile_mismatch(
                    closed,
                    "Both legs are gone on the venues (closed externally or liquidated). "
                    "Marked CLOSED; realized PnL unknown.",
                )
            )
            return

        # Exactly one leg survives — close it immediately.
        venue, side, entry_fill, live = (
            (position.long_venue, "long", position.long_fill, long_leg)
            if long_leg is not None
            else (position.short_venue, "short", position.short_fill, short_leg)
        )
        exchange = self._exchanges.get(venue)
        amount = live.amount if live is not None else Decimal("0")
        if exchange is None or amount <= 0:
            return
        try:
            close_fill = await exchange.close_position(
                to_ccxt_symbol(position.symbol, venue), side, amount
            )
        except TradingExchangeError as exc:
            logger.critical(
                "surviving_leg_close_failed",
                position_id=position.position_id,
                venue=venue,
                error=str(exc),
            )
            await self._notifier.send_html(
                format_reconcile_mismatch(
                    position,
                    f"One leg vanished (liquidated/manual) and closing the surviving "
                    f"{venue} leg FAILED: {exc}. Close manually NOW.",
                )
            )
            return

        pnl = leg_pnl(entry_fill, close_fill) if entry_fill is not None else Decimal("0")
        closed = position.closed(pnl, "leg_lost_emergency_close", now)
        await self._repository.save(closed)
        await self._notifier.send_html(
            format_reconcile_mismatch(
                closed,
                f"One leg was gone on the venue; emergency-closed the surviving "
                f"{venue} leg. Realized (surviving leg only): ${float(pnl):.2f}",
            )
        )

    def _venues(
        self, position: NeutralPosition
    ) -> tuple[TradingExchange, TradingExchange] | None:
        long_exchange = self._exchanges.get(position.long_venue)
        short_exchange = self._exchanges.get(position.short_venue)
        if long_exchange is None or short_exchange is None:
            logger.warning(
                "venue_not_available_for_position",
                position_id=position.position_id,
                long_venue=position.long_venue,
                short_venue=position.short_venue,
            )
            return None
        return long_exchange, short_exchange
