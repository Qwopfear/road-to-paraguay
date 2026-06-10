from __future__ import annotations

from decimal import Decimal

from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.entities.position import NeutralPosition
from pydantic import BaseModel


class QualifyDecision(BaseModel):
    model_config = {"frozen": True}

    ok: bool
    reason: str | None = None


class ExecutionPolicy:
    """Pure qualification logic: does a scanned opportunity warrant execution?

    Checks (in order): venue allowlist, APY floor, liquidity (OI rank),
    symbol-already-held dedupe, concurrent-position cap, total-notional cap.
    """

    def __init__(
        self,
        tradeable_exchanges: frozenset[str],
        min_apy: Decimal,
        capital_per_position_usd: Decimal,
        max_concurrent_positions: int,
        max_total_notional_usd: Decimal,
        max_oi_rank: int = 0,
    ) -> None:
        self._tradeable = frozenset(e.lower() for e in tradeable_exchanges)
        self._min_apy = min_apy
        self._capital = capital_per_position_usd
        self._max_concurrent = max_concurrent_positions
        self._total_cap = max_total_notional_usd
        self._max_oi_rank = max_oi_rank

    @staticmethod
    def deployed_notional(positions: list[NeutralPosition]) -> Decimal:
        """Total live notional across both legs of all active positions."""
        return sum(
            (p.notional_usd * 2 for p in positions if p.is_active),
            Decimal("0"),
        )

    def qualify(
        self,
        opportunity: FundingOpportunity,
        active_positions: list[NeutralPosition],
    ) -> QualifyDecision:
        if not self._tradeable:
            return QualifyDecision(ok=False, reason="no tradeable venues configured")

        long_v = opportunity.long_exchange.lower()
        short_v = opportunity.short_exchange.lower()
        if long_v not in self._tradeable or short_v not in self._tradeable:
            return QualifyDecision(ok=False, reason="venue not in tradeable allowlist")

        if opportunity.apy < self._min_apy:
            return QualifyDecision(ok=False, reason="apy below execution floor")

        if (
            self._max_oi_rank > 0
            and (opportunity.oi_rank is None or opportunity.oi_rank > self._max_oi_rank)
        ):
            return QualifyDecision(ok=False, reason="insufficient liquidity (oi rank)")

        active = [p for p in active_positions if p.is_active]
        if any(p.symbol.upper() == opportunity.symbol.upper() for p in active):
            return QualifyDecision(ok=False, reason="symbol already held")

        if len(active) >= self._max_concurrent:
            return QualifyDecision(ok=False, reason="max concurrent positions reached")

        # New position adds capital on each leg.
        if self.deployed_notional(active) + self._capital * 2 > self._total_cap:
            return QualifyDecision(ok=False, reason="total notional cap reached")

        return QualifyDecision(ok=True)
