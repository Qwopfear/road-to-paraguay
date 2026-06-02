"""Unit tests for all alert strategies."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.application.use_cases.strategies import (
    APYThresholdStrategy,
    ExchangeSpecificStrategy,
    NewOpportunityStrategy,
    OIRankFilterStrategy,
    OpportunityDisappearedStrategy,
    PersistentOpportunityStrategy,
    SpreadThresholdStrategy,
    TopNOpportunityStrategy,
)
from app.domain.entities.alert import AlertType
from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from tests.fixtures.funding_data import make_opportunity


@pytest.fixture
def repo() -> InMemoryOpportunityRepository:
    return InMemoryOpportunityRepository()


class TestSpreadThresholdStrategy:
    async def test_fires_when_spread_exceeds_threshold(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = SpreadThresholdStrategy(min_spread_bps=Decimal("20"))
        opp = make_opportunity(spread_bps=35.0)
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None
        assert alert.alert_type == AlertType.SPREAD_THRESHOLD
        assert alert.spread_bps == 35.0

    async def test_no_alert_below_threshold(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = SpreadThresholdStrategy(min_spread_bps=Decimal("50"))
        opp = make_opportunity(spread_bps=35.0)
        alert = await strategy.evaluate(opp, repo)
        assert alert is None

    async def test_disabled_strategy_returns_none(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = SpreadThresholdStrategy(min_spread_bps=Decimal("20"), enabled=False)
        opp = make_opportunity(spread_bps=100.0)
        alert = await strategy.evaluate(opp, repo)
        assert alert is None

    async def test_critical_severity_at_double_threshold(self, repo: InMemoryOpportunityRepository) -> None:
        from app.domain.entities.alert import AlertSeverity
        strategy = SpreadThresholdStrategy(min_spread_bps=Decimal("20"))
        opp = make_opportunity(spread_bps=40.0)  # exactly 2x threshold
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None
        assert alert.severity == AlertSeverity.CRITICAL


class TestAPYThresholdStrategy:
    async def test_fires_above_threshold(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = APYThresholdStrategy(min_apy=Decimal("100"))
        opp = make_opportunity(apy=382.0)
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None
        assert alert.alert_type == AlertType.APY_THRESHOLD

    async def test_no_alert_below_threshold(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = APYThresholdStrategy(min_apy=Decimal("500"))
        opp = make_opportunity(apy=382.0)
        alert = await strategy.evaluate(opp, repo)
        assert alert is None

    async def test_exact_threshold_fires(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = APYThresholdStrategy(min_apy=Decimal("382"))
        opp = make_opportunity(apy=382.0)
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None


class TestNewOpportunityStrategy:
    async def test_fires_on_first_appearance(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = NewOpportunityStrategy()
        opp = make_opportunity(consecutive_count=1)
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None
        assert alert.alert_type == AlertType.NEW_OPPORTUNITY

    async def test_no_alert_on_subsequent_appearances(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = NewOpportunityStrategy()
        opp = make_opportunity(consecutive_count=2)
        alert = await strategy.evaluate(opp, repo)
        assert alert is None

    async def test_no_alert_on_count_three(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = NewOpportunityStrategy()
        opp = make_opportunity(consecutive_count=3)
        assert await strategy.evaluate(opp, repo) is None


class TestPersistentOpportunityStrategy:
    async def test_fires_at_exact_threshold(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = PersistentOpportunityStrategy(min_consecutive_checks=3)
        opp = make_opportunity(consecutive_count=3)
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None
        assert alert.alert_type == AlertType.PERSISTENT_OPPORTUNITY

    async def test_no_alert_below_threshold(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = PersistentOpportunityStrategy(min_consecutive_checks=3)
        opp = make_opportunity(consecutive_count=2)
        assert await strategy.evaluate(opp, repo) is None

    async def test_no_alert_above_threshold(self, repo: InMemoryOpportunityRepository) -> None:
        # Avoids alert storms — only fires at the exact threshold
        strategy = PersistentOpportunityStrategy(min_consecutive_checks=3)
        opp = make_opportunity(consecutive_count=5)
        assert await strategy.evaluate(opp, repo) is None

    def test_invalid_threshold_raises(self) -> None:
        with pytest.raises(ValueError, match="min_consecutive_checks"):
            PersistentOpportunityStrategy(min_consecutive_checks=1)


class TestOpportunityDisappearedStrategy:
    async def test_fires_for_removed_opportunity(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = OpportunityDisappearedStrategy()
        opp = make_opportunity(consecutive_count=2)
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None
        assert alert.alert_type == AlertType.OPPORTUNITY_DISAPPEARED

    async def test_no_alert_for_single_check_opportunity(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = OpportunityDisappearedStrategy(min_consecutive_seen=2)
        opp = make_opportunity(consecutive_count=1)
        assert await strategy.evaluate(opp, repo) is None


class TestTopNOpportunityStrategy:
    async def test_fires_when_in_top_n(self, repo: InMemoryOpportunityRepository) -> None:
        for sym, apy in [("ETH", 100.0), ("SOL", 200.0), ("XRP", 50.0)]:
            opp = make_opportunity(symbol=sym, apy=apy)
            await repo.save(opp)

        strategy = TopNOpportunityStrategy(top_n=2)
        btc = make_opportunity(symbol="BTC", apy=382.0)
        await repo.save(btc)

        alert = await strategy.evaluate(btc, repo)
        assert alert is not None
        assert alert.alert_type == AlertType.TOP_N_OPPORTUNITY

    async def test_no_alert_outside_top_n(self, repo: InMemoryOpportunityRepository) -> None:
        for sym, apy in [("ETH", 500.0), ("SOL", 400.0), ("XRP", 300.0)]:
            await repo.save(make_opportunity(symbol=sym, apy=apy))

        strategy = TopNOpportunityStrategy(top_n=2)
        xrp = make_opportunity(symbol="BTC", apy=50.0)
        await repo.save(xrp)
        alert = await strategy.evaluate(xrp, repo)
        assert alert is None

    def test_invalid_top_n_raises(self) -> None:
        with pytest.raises(ValueError):
            TopNOpportunityStrategy(top_n=0)


class TestExchangeSpecificStrategy:
    async def test_fires_for_watched_long_exchange(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = ExchangeSpecificStrategy(watch_exchanges=["hyperliquid"])
        opp = make_opportunity(long_exchange="hyperliquid", short_exchange="binance")
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None
        assert alert.alert_type == AlertType.EXCHANGE_SPECIFIC

    async def test_fires_for_watched_short_exchange(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = ExchangeSpecificStrategy(watch_exchanges=["binance"])
        opp = make_opportunity(long_exchange="hyperliquid", short_exchange="binance")
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None

    async def test_no_alert_for_unwatched_exchange(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = ExchangeSpecificStrategy(watch_exchanges=["okx"])
        opp = make_opportunity(long_exchange="hyperliquid", short_exchange="binance")
        assert await strategy.evaluate(opp, repo) is None

    async def test_empty_watch_list_disables_strategy(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = ExchangeSpecificStrategy(watch_exchanges=[])
        opp = make_opportunity()
        assert await strategy.evaluate(opp, repo) is None

    async def test_case_insensitive_match(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = ExchangeSpecificStrategy(watch_exchanges=["HYPERLIQUID"])
        opp = make_opportunity(long_exchange="hyperliquid")
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None


class TestOIRankFilterStrategy:
    async def test_fires_within_rank(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = OIRankFilterStrategy(max_oi_rank=5)
        opp = make_opportunity(oi_rank=3)
        alert = await strategy.evaluate(opp, repo)
        assert alert is not None
        assert alert.alert_type == AlertType.OI_RANK_FILTER

    async def test_no_alert_outside_rank(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = OIRankFilterStrategy(max_oi_rank=5)
        opp = make_opportunity(oi_rank=10)
        assert await strategy.evaluate(opp, repo) is None

    async def test_no_alert_when_oi_rank_missing(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = OIRankFilterStrategy(max_oi_rank=5)
        opp = make_opportunity(oi_rank=None)
        assert await strategy.evaluate(opp, repo) is None

    async def test_zero_max_disables_strategy(self, repo: InMemoryOpportunityRepository) -> None:
        strategy = OIRankFilterStrategy(max_oi_rank=0)
        opp = make_opportunity(oi_rank=1)
        assert await strategy.evaluate(opp, repo) is None
