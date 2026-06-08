"""Unit tests for SendReliableDigestUseCase."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.application.use_cases.send_reliable_digest import SendReliableDigestUseCase
from app.domain.services.reliability_service import ReliabilityScorer
from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from tests.fixtures.funding_data import make_opportunity

_UTC = timezone.utc


def _ts_series(rate: float, hours: int = 8) -> list[tuple[datetime, Decimal]]:
    return [
        (datetime(2026, 5, 26, i, 0, 0, tzinfo=_UTC), Decimal(str(rate)))
        for i in range(hours)
    ]


def _build_use_case(
    repo: InMemoryOpportunityRepository,
    series: dict | None = None,
    min_reliability: float = 0.5,
    top_n: int = 10,
    tradeable_exchanges: frozenset[str] | None = None,
) -> tuple[SendReliableDigestUseCase, MagicMock]:
    historical_repo = MagicMock()
    historical_repo.get_series = AsyncMock(return_value=series or {})
    scorer = ReliabilityScorer(window_hours=10)
    notifier = MagicMock()
    notifier.send_html = AsyncMock()
    use_case = SendReliableDigestUseCase(
        opportunity_repository=repo,
        historical_repository=historical_repo,
        scorer=scorer,
        notifier=notifier,
        top_n=top_n,
        min_reliability=Decimal(str(min_reliability)),
        window_hours=10,
        tradeable_exchanges=tradeable_exchanges,
    )
    return use_case, notifier


class TestSendReliableDigestNoOpportunities:
    async def test_no_opportunities_skips_send(self) -> None:
        repo = InMemoryOpportunityRepository()
        use_case, notifier = _build_use_case(repo)
        await use_case.execute()
        notifier.send_html.assert_not_called()


class TestSendReliableDigestFiltering:
    async def test_below_min_reliability_excluded(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity(symbol="BTC"))
        use_case, notifier = _build_use_case(repo, series={}, min_reliability=0.5)
        await use_case.execute()
        msg = notifier.send_html.call_args[0][0]
        assert "No qualifying" in msg

    async def test_with_history_passes_filter(self) -> None:
        repo = InMemoryOpportunityRepository()
        opp = make_opportunity(symbol="BTC", long_exchange="hyperliquid", short_exchange="binance")
        await repo.save(opp)
        series = {
            "hyperliquid": _ts_series(0.0001),
            "binance": _ts_series(0.0003),
        }
        use_case, notifier = _build_use_case(repo, series=series, min_reliability=0.0)
        await use_case.execute()
        msg = notifier.send_html.call_args[0][0]
        assert "BTC" in msg


class TestSendReliableDigestTradeableAllowlist:
    _SERIES = {
        "hyperliquid": _ts_series(0.0001),
        "binance": _ts_series(0.0003),
        "decibel": _ts_series(0.0001),
    }

    async def test_empty_allowlist_allows_all(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity(symbol="BTC", long_exchange="decibel", short_exchange="binance"))
        use_case, notifier = _build_use_case(
            repo, series=self._SERIES, min_reliability=0.0, tradeable_exchanges=None
        )
        await use_case.execute()
        msg = notifier.send_html.call_args[0][0]
        assert "BTC" in msg

    async def test_both_legs_tradeable_included(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity(symbol="BTC", long_exchange="hyperliquid", short_exchange="binance"))
        use_case, notifier = _build_use_case(
            repo,
            series=self._SERIES,
            min_reliability=0.0,
            tradeable_exchanges=frozenset({"hyperliquid", "binance"}),
        )
        await use_case.execute()
        msg = notifier.send_html.call_args[0][0]
        assert "BTC" in msg

    async def test_one_leg_non_tradeable_excluded(self) -> None:
        repo = InMemoryOpportunityRepository()
        # 'decibel' not in allowlist → opportunity filtered out
        await repo.save(make_opportunity(symbol="BTC", long_exchange="decibel", short_exchange="binance"))
        use_case, notifier = _build_use_case(
            repo,
            series=self._SERIES,
            min_reliability=0.0,
            tradeable_exchanges=frozenset({"hyperliquid", "binance"}),
        )
        await use_case.execute()
        msg = notifier.send_html.call_args[0][0]
        assert "No qualifying" in msg

    async def test_allowlist_is_case_insensitive(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity(symbol="BTC", long_exchange="Hyperliquid", short_exchange="Binance"))
        use_case, notifier = _build_use_case(
            repo,
            series=self._SERIES,
            min_reliability=0.0,
            tradeable_exchanges=frozenset({"hyperliquid", "binance"}),
        )
        await use_case.execute()
        msg = notifier.send_html.call_args[0][0]
        assert "BTC" in msg


class TestSendReliableDigestOrdering:
    async def test_sorted_by_adjusted_apy_descending(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity(symbol="ETH", apy=50.0))
        await repo.save(make_opportunity(symbol="BTC", apy=200.0))
        await repo.save(make_opportunity(symbol="SOL", apy=120.0))

        series = {
            "hyperliquid": _ts_series(0.0001),
            "binance": _ts_series(0.0003),
        }
        use_case, notifier = _build_use_case(repo, series=series, min_reliability=0.0)
        await use_case.execute()

        msg = notifier.send_html.call_args[0][0]
        btc_pos = msg.index("BTC")
        sol_pos = msg.index("SOL")
        eth_pos = msg.index("ETH")
        assert btc_pos < sol_pos < eth_pos


class TestSendReliableDigestTopNCap:
    async def test_top_n_respected(self) -> None:
        repo = InMemoryOpportunityRepository()
        for i in range(15):
            await repo.save(make_opportunity(symbol=f"SYM{i}", apy=float(100 - i)))

        series = {
            "hyperliquid": _ts_series(0.0001),
            "binance": _ts_series(0.0003),
        }
        use_case, notifier = _build_use_case(
            repo, series=series, min_reliability=0.0, top_n=5
        )
        await use_case.execute()

        msg = notifier.send_html.call_args[0][0]
        rank_lines = [line for line in msg.splitlines() if line.strip().startswith("#")]
        assert len(rank_lines) <= 5

    async def test_send_html_called_exactly_once(self) -> None:
        repo = InMemoryOpportunityRepository()
        await repo.save(make_opportunity())
        use_case, notifier = _build_use_case(repo, series={})
        await use_case.execute()
        assert notifier.send_html.call_count == 1

    async def test_default_top_n_is_ten(self) -> None:
        repo = InMemoryOpportunityRepository()
        for i in range(12):
            await repo.save(make_opportunity(symbol=f"SYM{i}", apy=float(100 - i)))

        series = {
            "hyperliquid": _ts_series(0.0001),
            "binance": _ts_series(0.0003),
        }
        use_case, notifier = _build_use_case(
            repo, series=series, min_reliability=0.0, top_n=10
        )
        await use_case.execute()
        msg = notifier.send_html.call_args[0][0]
        rank_lines = [line for line in msg.splitlines() if line.strip().startswith("#")]
        assert len(rank_lines) <= 10
