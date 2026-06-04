from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal

import structlog

from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.entities.scored_opportunity import ScoredOpportunity
from app.domain.value_objects.reliability import ReliabilityScore

logger = structlog.get_logger(__name__)

_ZERO = Decimal("0")
_ONE = Decimal("1")
_Q6 = Decimal("0.000001")
_Q4 = Decimal("0.0001")


class ReliabilityScorer:
    """Pure, I/O-free domain service.

    Scores a funding opportunity by analysing how stable its spread has been
    over a historical window.  All weights and the window length are injected.
    """

    def __init__(
        self,
        window_hours: int = 168,
        weight_positive_fraction: Decimal = Decimal("0.6"),
        weight_volatility: Decimal = Decimal("0.2"),
        weight_completeness: Decimal = Decimal("0.2"),
    ) -> None:
        self._window_hours = window_hours
        self._w_pf = weight_positive_fraction
        self._w_vol = weight_volatility
        self._w_comp = weight_completeness

    def score(
        self,
        opportunity: FundingOpportunity,
        series: dict[str, list[tuple[datetime, Decimal]]],
    ) -> ScoredOpportunity:
        """Score *opportunity* against historical *series*."""
        long_pts = series.get(opportunity.long_exchange, [])
        short_pts = series.get(opportunity.short_exchange, [])

        if not long_pts or not short_pts:
            logger.debug(
                "reliability_no_data",
                symbol=opportunity.symbol,
                long_exchange=opportunity.long_exchange,
                short_exchange=opportunity.short_exchange,
            )
            return self._no_data(opportunity)

        long_map: dict[datetime, Decimal] = {ts: r for ts, r in long_pts}
        short_map: dict[datetime, Decimal] = {ts: r for ts, r in short_pts}
        common_ts = sorted(set(long_map) & set(short_map))

        if not common_ts:
            return self._no_data(opportunity)

        spreads = [short_map[ts] - long_map[ts] for ts in common_ts]
        n = len(spreads)

        positive_fraction = Decimal(str(sum(1 for s in spreads if s > _ZERO) / n))
        mean_spread = sum(spreads, _ZERO) / Decimal(str(n))

        # Coefficient of variation, clipped to [0, 1]; lower = more stable
        if n > 1:
            mean_f = float(mean_spread)
            variance = sum((float(s) - mean_f) ** 2 for s in spreads) / (n - 1)
            std_dev = math.sqrt(variance)
            abs_mean = abs(mean_f)
            norm_vol = min(std_dev / abs_mean, 1.0) if abs_mean > 1e-10 else 1.0
        else:
            norm_vol = 1.0

        volatility = Decimal(str(round(norm_vol, 6)))
        data_completeness = Decimal(str(min(1.0, n / max(1, self._window_hours))))

        raw_score = (
            self._w_pf * positive_fraction
            + self._w_vol * (_ONE - volatility)
            + self._w_comp * data_completeness
        )
        clamped = max(_ZERO, min(_ONE, raw_score)).quantize(_Q6)

        reliability = ReliabilityScore(
            score=clamped,
            positive_fraction=positive_fraction.quantize(_Q6),
            mean_spread=mean_spread.quantize(_Q6),
            volatility=volatility,
            data_completeness=data_completeness.quantize(_Q6),
            sample_size=n,
        )
        adjusted_apy = (opportunity.apy * clamped).quantize(_Q4)

        logger.debug(
            "opportunity_scored",
            symbol=opportunity.symbol,
            score=float(clamped),
            sample_size=n,
            positive_fraction=float(positive_fraction),
        )
        return ScoredOpportunity(
            opportunity=opportunity,
            reliability=reliability,
            reliability_adjusted_apy=adjusted_apy,
        )

    def _no_data(self, opportunity: FundingOpportunity) -> ScoredOpportunity:
        zero = ReliabilityScore(
            score=_ZERO,
            positive_fraction=_ZERO,
            mean_spread=_ZERO,
            volatility=_ONE,
            data_completeness=_ZERO,
            sample_size=0,
        )
        return ScoredOpportunity(
            opportunity=opportunity,
            reliability=zero,
            reliability_adjusted_apy=_ZERO,
        )
