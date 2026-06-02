"""Unit tests for the AlertEngine orchestrator."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.application.interfaces.alert_strategy import AlertStrategy
from app.application.services.alert_engine import AlertEngine
from app.domain.entities.alert import AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from tests.fixtures.funding_data import make_alert, make_opportunity


def _mock_strategy(name: str, returns_alert: bool = True) -> AlertStrategy:
    strategy = MagicMock(spec=AlertStrategy)
    strategy.name = name
    strategy.is_enabled = True
    alert = make_alert() if returns_alert else None
    strategy.evaluate = AsyncMock(return_value=alert)
    return strategy


def _disabled_strategy() -> AlertStrategy:
    strategy = MagicMock(spec=AlertStrategy)
    strategy.name = "disabled"
    strategy.is_enabled = False
    strategy.evaluate = AsyncMock(return_value=make_alert())
    return strategy


class TestAlertEngine:
    async def test_returns_alerts_from_all_strategies(
        self,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        engine = AlertEngine([_mock_strategy("a"), _mock_strategy("b")])
        opp = make_opportunity()
        alerts = await engine.evaluate(opp, repository)
        assert len(alerts) == 2

    async def test_disabled_strategies_are_excluded(
        self,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        engine = AlertEngine([_mock_strategy("a"), _disabled_strategy()])
        opp = make_opportunity()
        alerts = await engine.evaluate(opp, repository)
        assert len(alerts) == 1

    async def test_none_results_are_filtered_out(
        self,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        engine = AlertEngine([_mock_strategy("fires", True), _mock_strategy("silent", False)])
        opp = make_opportunity()
        alerts = await engine.evaluate(opp, repository)
        assert len(alerts) == 1

    async def test_strategy_failure_does_not_block_others(
        self,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        failing = MagicMock(spec=AlertStrategy)
        failing.name = "failing"
        failing.is_enabled = True
        failing.evaluate = AsyncMock(side_effect=RuntimeError("boom"))

        working = _mock_strategy("working")
        engine = AlertEngine([failing, working])
        opp = make_opportunity()
        alerts = await engine.evaluate(opp, repository)
        assert len(alerts) == 1

    async def test_evaluate_many_aggregates_alerts(
        self,
        repository: InMemoryOpportunityRepository,
    ) -> None:
        engine = AlertEngine([_mock_strategy("s")])
        opps = [make_opportunity(symbol=s) for s in ["BTC", "ETH", "SOL"]]
        alerts = await engine.evaluate_many(opps, repository)
        assert len(alerts) == 3

    def test_strategy_count(self) -> None:
        engine = AlertEngine([_mock_strategy("a"), _mock_strategy("b"), _disabled_strategy()])
        assert engine.strategy_count == 2
