from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import structlog
from app.application.interfaces.notifier import Notifier
from app.application.interfaces.trading_exchange import TradingExchange, TradingExchangeError
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.entities.order import OrderFill, OrderRequest, OrderSide
from app.domain.entities.position import NeutralPosition
from app.domain.repositories.position_repository import PositionRepository
from app.domain.services.execution_policy import ExecutionPolicy
from app.domain.services.position_sizer import PositionSizer
from app.domain.services.venue_priority import liquidity_rank
from app.infrastructure.notifications.formatters import (
    format_position_failed,
    format_position_opened,
    format_position_rolled_back,
    format_rollback_failure,
)
from app.infrastructure.trading.symbol_mapper import to_ccxt_symbol

logger = structlog.get_logger(__name__)


class OpenPositionUseCase:
    """Opens delta-neutral positions for qualified opportunities.

    Safety order of operations (plan §2): qualify -> re-validate live funding
    on both venues -> size -> persist OPENING intent -> leg A (less liquid)
    -> leg B -> persist OPEN. On leg-A failure: FAILED (no exposure). On
    leg-B failure: market-close leg A, persist ROLLED_BACK, alert. If even
    the rollback close fails the position stays OPENING (active) and a
    critical alert demands manual intervention; reconciliation keeps watching.
    """

    def __init__(
        self,
        exchanges: dict[str, TradingExchange],
        repository: PositionRepository,
        sizer: PositionSizer,
        policy: ExecutionPolicy,
        notifier: Notifier,
        min_entry_net_funding_bps: Decimal,
    ) -> None:
        self._exchanges = exchanges
        self._repository = repository
        self._sizer = sizer
        self._policy = policy
        self._notifier = notifier
        self._min_entry_bps = min_entry_net_funding_bps

    async def execute(self, opportunities: list[FundingOpportunity]) -> list[NeutralPosition]:
        """Try to open positions for ranked *opportunities*; returns positions opened."""
        opened: list[NeutralPosition] = []
        for opportunity in opportunities:
            active = await self._repository.get_active()
            decision = self._policy.qualify(opportunity, active)
            if not decision.ok:
                logger.debug(
                    "opportunity_not_qualified",
                    opportunity=str(opportunity),
                    reason=decision.reason,
                )
                continue
            position = await self._try_open(opportunity, active)
            if position is not None:
                opened.append(position)
        return opened

    async def _try_open(
        self,
        opportunity: FundingOpportunity,
        active: list[NeutralPosition],
    ) -> NeutralPosition | None:
        long_venue = opportunity.long_exchange.lower()
        short_venue = opportunity.short_exchange.lower()
        long_exchange = self._exchanges.get(long_venue)
        short_exchange = self._exchanges.get(short_venue)
        if long_exchange is None or short_exchange is None:
            logger.warning(
                "venue_not_built", long_venue=long_venue, short_venue=short_venue
            )
            return None

        long_symbol = to_ccxt_symbol(opportunity.symbol, long_venue)
        short_symbol = to_ccxt_symbol(opportunity.symbol, short_venue)

        # Re-validate against *live* venue data — never trade on Loris numbers.
        try:
            long_funding = await long_exchange.funding_info(long_symbol)
            short_funding = await short_exchange.funding_info(short_symbol)
            long_market = await long_exchange.market_info(long_symbol)
            short_market = await short_exchange.market_info(short_symbol)
        except TradingExchangeError as exc:
            logger.warning("live_validation_failed", symbol=opportunity.symbol, error=str(exc))
            return None

        net_bps = short_funding.rate_bps_per_day - long_funding.rate_bps_per_day
        if net_bps < self._min_entry_bps:
            logger.info(
                "edge_gone_at_venue",
                symbol=opportunity.symbol,
                live_net_bps_per_day=str(net_bps),
                required=str(self._min_entry_bps),
            )
            return None

        sizing = self._sizer.size(
            long_market,
            short_market,
            deployed_long_venue_usd=self._deployed_on_venue(active, long_venue),
            deployed_short_venue_usd=self._deployed_on_venue(active, short_venue),
            deployed_total_usd=ExecutionPolicy.deployed_notional(active),
        )
        if not sizing.ok:
            logger.info("sizing_rejected", symbol=opportunity.symbol, reason=sizing.reason)
            return None

        now = datetime.now(UTC)
        position = NeutralPosition(
            symbol=opportunity.symbol,
            long_venue=long_venue,
            short_venue=short_venue,
            notional_usd=sizing.notional_usd,
            entry_long_rate=long_funding.rate,
            entry_short_rate=short_funding.rate,
            entry_apy=opportunity.apy,
            created_at=now,
        )
        # Intent record FIRST — a crash after this point can never hide exposure.
        await self._repository.save(position)

        legs = self._leg_order(
            (long_exchange, long_symbol, OrderSide.BUY),
            (short_exchange, short_symbol, OrderSide.SELL),
        )
        return await self._place_legs(position, sizing.amount, legs)

    async def _place_legs(
        self,
        position: NeutralPosition,
        amount: Decimal,
        legs: list[tuple[TradingExchange, str, OrderSide]],
    ) -> NeutralPosition | None:
        (first_ex, first_sym, first_side), (second_ex, second_sym, second_side) = legs
        now = datetime.now(UTC)

        try:
            first_fill = await first_ex.place_market_order(
                OrderRequest(
                    venue=first_ex.name, symbol=first_sym, side=first_side, amount=amount
                )
            )
        except TradingExchangeError as exc:
            failed = position.failed(f"leg A ({first_ex.name}) rejected: {exc}", now)
            await self._repository.save(failed)
            await self._notifier.send_html(format_position_failed(failed))
            logger.warning("leg_a_failed", position_id=position.position_id, error=str(exc))
            return None

        try:
            second_fill = await second_ex.place_market_order(
                OrderRequest(
                    venue=second_ex.name, symbol=second_sym, side=second_side, amount=amount
                )
            )
        except TradingExchangeError as exc:
            logger.error(
                "leg_b_failed_rolling_back",
                position_id=position.position_id,
                error=str(exc),
            )
            await self._roll_back(position, first_ex, first_fill, str(exc))
            return None

        fills = {fill.venue: fill for fill in (first_fill, second_fill)}
        opened = position.opened(
            long_fill=fills[position.long_venue],
            short_fill=fills[position.short_venue],
            now=datetime.now(UTC),
        )
        await self._repository.save(opened)
        await self._notifier.send_html(format_position_opened(opened))
        logger.info(
            "position_opened",
            position_id=opened.position_id,
            symbol=opened.symbol,
            notional_usd=str(opened.notional_usd),
        )
        return opened

    async def _roll_back(
        self,
        position: NeutralPosition,
        filled_exchange: TradingExchange,
        fill: OrderFill,
        error: str,
    ) -> None:
        side = "long" if fill.side is OrderSide.BUY else "short"
        try:
            close_fill = await filled_exchange.close_position(fill.symbol, side, fill.amount)
        except TradingExchangeError as close_exc:
            # Worst case: naked exposure we could not close. Keep the position
            # active so reconciliation retries, and demand manual action.
            logger.critical(
                "rollback_close_failed_naked_exposure",
                position_id=position.position_id,
                venue=filled_exchange.name,
                error=str(close_exc),
            )
            await self._notifier.send_html(format_rollback_failure(position, str(close_exc)))
            return None

        direction = Decimal("1") if side == "long" else Decimal("-1")
        pnl = (close_fill.price - fill.price) * fill.amount * direction
        pnl -= fill.fee_usd + close_fill.fee_usd
        rolled = position.rolled_back(
            f"leg B failed, leg A closed: {error}",
            datetime.now(UTC),
            realized_pnl_usd=pnl,
        )
        await self._repository.save(rolled)
        await self._notifier.send_html(format_position_rolled_back(rolled))
        return None

    @staticmethod
    def _leg_order(
        long_leg: tuple[TradingExchange, str, OrderSide],
        short_leg: tuple[TradingExchange, str, OrderSide],
    ) -> list[tuple[TradingExchange, str, OrderSide]]:
        """Less-liquid venue first, so the liquid leg completes the hedge."""
        return sorted([long_leg, short_leg], key=lambda leg: liquidity_rank(leg[0].name))

    @staticmethod
    def _deployed_on_venue(positions: list[NeutralPosition], venue: str) -> Decimal:
        return sum(
            (
                p.notional_usd
                for p in positions
                if p.is_active and venue in (p.long_venue, p.short_venue)
            ),
            Decimal("0"),
        )
