from __future__ import annotations

from decimal import Decimal

from app.domain.entities.position import NeutralPosition
from app.domain.value_objects.market import ExchangePosition, FundingInfo
from pydantic import BaseModel


class ExitDecision(BaseModel):
    model_config = {"frozen": True}

    should_close: bool
    reason: str | None = None
    net_funding_bps_per_day: Decimal | None = None
    unrealized_pnl_usd: Decimal | None = None


class ExitPolicy:
    """Pure exit logic for an OPEN delta-neutral position.

    Close when either:
    - the live net funding edge (short-venue funding received minus long-venue
      funding paid, normalized to bps/day) compresses to/below the floor, or
    - the combined unrealized PnL of both legs breaches the stop-loss,
      expressed in bps of position notional (covers leg drift and liquidation
      risk in one number).
    """

    def __init__(self, exit_min_funding_bps: Decimal, stop_loss_bps: Decimal) -> None:
        if stop_loss_bps <= 0:
            raise ValueError("stop_loss_bps must be positive")
        self._min_funding_bps = exit_min_funding_bps
        self._stop_loss_bps = stop_loss_bps

    def evaluate(
        self,
        position: NeutralPosition,
        long_funding: FundingInfo,
        short_funding: FundingInfo,
        long_leg: ExchangePosition | None,
        short_leg: ExchangePosition | None,
    ) -> ExitDecision:
        # We are long where funding is cheap (long pays rate, receives if negative)
        # and short where funding is rich (short receives rate).
        net_bps = short_funding.rate_bps_per_day - long_funding.rate_bps_per_day

        unrealized = Decimal("0")
        if long_leg is not None:
            unrealized += long_leg.unrealized_pnl_usd
        if short_leg is not None:
            unrealized += short_leg.unrealized_pnl_usd

        stop_loss_usd = position.notional_usd * self._stop_loss_bps / Decimal("10000")
        if unrealized <= -stop_loss_usd:
            return ExitDecision(
                should_close=True,
                reason="stop_loss",
                net_funding_bps_per_day=net_bps,
                unrealized_pnl_usd=unrealized,
            )

        if net_bps <= self._min_funding_bps:
            return ExitDecision(
                should_close=True,
                reason="funding_compressed",
                net_funding_bps_per_day=net_bps,
                unrealized_pnl_usd=unrealized,
            )

        return ExitDecision(
            should_close=False,
            net_funding_bps_per_day=net_bps,
            unrealized_pnl_usd=unrealized,
        )
