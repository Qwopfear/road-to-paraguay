"""Unit tests for ReliabilityScorer domain service."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.domain.services.reliability_service import ReliabilityScorer
from tests.fixtures.funding_data import make_opportunity

_UTC = timezone.utc
_SCORER = ReliabilityScorer(window_hours=10)  # small window for easier maths


def _ts(hour: int) -> datetime:
    return datetime(2026, 5, 26, hour, 0, 0, tzinfo=_UTC)


def _series(
    long_rates: list[float],
    short_rates: list[float],
    long_ex: str = "hyperliquid",
    short_ex: str = "binance",
) -> dict[str, list[tuple[datetime, Decimal]]]:
    assert len(long_rates) == len(short_rates)
    return {
        long_ex: [(_ts(i), Decimal(str(r))) for i, r in enumerate(long_rates)],
        short_ex: [(_ts(i), Decimal(str(r))) for i, r in enumerate(short_rates)],
    }


class TestReliabilityScorerAllPositive:
    def test_high_score(self) -> None:
        opp = make_opportunity()
        series = _series(
            long_rates=[0.0001] * 10,
            short_rates=[0.0002] * 10,
        )
        result = _SCORER.score(opp, series)
        assert result.reliability.score >= Decimal("0.7")

    def test_positive_fraction_one(self) -> None:
        opp = make_opportunity()
        series = _series(
            long_rates=[0.0001] * 10,
            short_rates=[0.0002] * 10,
        )
        result = _SCORER.score(opp, series)
        assert result.reliability.positive_fraction == Decimal("1.000000")

    def test_adjusted_apy_proportional(self) -> None:
        opp = make_opportunity(apy=100.0)
        series = _series(
            long_rates=[0.0001] * 10,
            short_rates=[0.0002] * 10,
        )
        result = _SCORER.score(opp, series)
        expected = Decimal("100.0") * result.reliability.score
        assert abs(result.reliability_adjusted_apy - expected.quantize(Decimal("0.0001"))) < Decimal("0.001")


class TestReliabilityScorerFlapping:
    def test_low_positive_fraction(self) -> None:
        opp = make_opportunity()
        # alternating positive / negative spread
        longs = [0.0001, 0.0002] * 5
        shorts = [0.0002, 0.0001] * 5
        series = _series(longs, shorts)
        result = _SCORER.score(opp, series)
        assert result.reliability.positive_fraction == Decimal("0.500000")

    def test_score_lower_than_all_positive(self) -> None:
        opp = make_opportunity()
        stable_series = _series([0.0001] * 10, [0.0002] * 10)
        flap_series = _series([0.0001, 0.0002] * 5, [0.0002, 0.0001] * 5)
        stable = _SCORER.score(opp, stable_series)
        flapping = _SCORER.score(opp, flap_series)
        assert flapping.reliability.score < stable.reliability.score


class TestReliabilityScorerAllNegative:
    def test_zero_positive_fraction(self) -> None:
        opp = make_opportunity()
        # spread is always negative (short < long)
        series = _series(
            long_rates=[0.0003] * 10,
            short_rates=[0.0001] * 10,
        )
        result = _SCORER.score(opp, series)
        assert result.reliability.positive_fraction == Decimal("0.000000")

    def test_low_score(self) -> None:
        # Stable-but-negative spread: gets stability + completeness credit (0.4)
        # but positive_fraction=0 keeps it below the default min_reliability of 0.5
        opp = make_opportunity()
        series = _series([0.0003] * 10, [0.0001] * 10)
        result = _SCORER.score(opp, series)
        assert result.reliability.score < Decimal("0.5")

    def test_adjusted_apy_is_low(self) -> None:
        opp = make_opportunity(apy=100.0)
        series = _series([0.0003] * 10, [0.0001] * 10)
        result = _SCORER.score(opp, series)
        assert result.reliability_adjusted_apy < Decimal("50")


class TestReliabilityScorerDataCompleteness:
    def test_sparse_data_reduces_completeness(self) -> None:
        scorer_168 = ReliabilityScorer(window_hours=168)
        opp = make_opportunity()
        # Only 10 points in a 168-hour window → completeness ≈ 10/168
        series = _series([0.0001] * 10, [0.0002] * 10)
        result = scorer_168.score(opp, series)
        expected = Decimal(str(10 / 168))
        assert abs(result.reliability.data_completeness - expected) < Decimal("0.01")

    def test_full_window_completeness_capped_at_one(self) -> None:
        scorer_5 = ReliabilityScorer(window_hours=5)
        opp = make_opportunity()
        series = _series([0.0001] * 10, [0.0002] * 10)
        result = scorer_5.score(opp, series)
        assert result.reliability.data_completeness == Decimal("1.000000")


class TestReliabilityScorerNoData:
    def test_empty_series_returns_zero_score(self) -> None:
        opp = make_opportunity()
        result = _SCORER.score(opp, {})
        assert result.reliability.score == Decimal("0")
        assert result.reliability.sample_size == 0
        assert result.reliability_adjusted_apy == Decimal("0")

    def test_missing_long_exchange_returns_zero(self) -> None:
        opp = make_opportunity(long_exchange="hyperliquid", short_exchange="binance")
        series: dict = {
            "binance": [(_ts(0), Decimal("0.0002"))],
            # "hyperliquid" absent
        }
        result = _SCORER.score(opp, series)
        assert result.reliability.score == Decimal("0")

    def test_missing_short_exchange_returns_zero(self) -> None:
        opp = make_opportunity(long_exchange="hyperliquid", short_exchange="binance")
        series: dict = {
            "hyperliquid": [(_ts(0), Decimal("0.0001"))],
        }
        result = _SCORER.score(opp, series)
        assert result.reliability.score == Decimal("0")

    def test_no_common_timestamps_returns_zero(self) -> None:
        opp = make_opportunity()
        series = {
            "hyperliquid": [(_ts(0), Decimal("0.0001"))],
            "binance": [(_ts(1), Decimal("0.0002"))],  # different hour
        }
        result = _SCORER.score(opp, series)
        assert result.reliability.score == Decimal("0")


class TestReliabilityScorerSinglePoint:
    def test_single_point_max_volatility(self) -> None:
        opp = make_opportunity()
        series = {
            "hyperliquid": [(_ts(0), Decimal("0.0001"))],
            "binance": [(_ts(0), Decimal("0.0002"))],
        }
        result = _SCORER.score(opp, series)
        assert result.reliability.volatility == Decimal("1.000000")
        assert result.reliability.sample_size == 1


class TestReliabilityScorerCustomWeights:
    def test_custom_weights_affect_score(self) -> None:
        # Give all weight to completeness — sparse data gets low score even with
        # 100% positive spreads
        scorer = ReliabilityScorer(
            window_hours=100,
            weight_positive_fraction=Decimal("0"),
            weight_volatility=Decimal("0"),
            weight_completeness=Decimal("1"),
        )
        opp = make_opportunity()
        series = _series([0.0001] * 5, [0.0002] * 5)  # 5/100 = 5% complete
        result = scorer.score(opp, series)
        assert result.reliability.score < Decimal("0.1")
