"""Unit tests for the scheduler's execution entry hook and position monitor."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.application.services.execution_state import ExecutionState
from app.scheduler.funding_scheduler import FundingScheduler
from tests.fixtures.funding_data import make_opportunity


def make_scheduler(
    open_uc: MagicMock | None,
    manage_uc: MagicMock | None,
    repository: MagicMock | None,
    state: ExecutionState | None,
) -> FundingScheduler:
    scan = MagicMock()
    scan.execute = AsyncMock(return_value=[])
    return FundingScheduler(
        scan_use_case=scan,
        notify_use_case=MagicMock(),
        reliable_digest_use_case=MagicMock(),
        interval_seconds=60,
        digest_interval_seconds=3600,
        open_position_use_case=open_uc,
        manage_positions_use_case=manage_uc,
        opportunity_repository=repository,
        execution_state=state,
    )


@pytest.fixture
def open_uc() -> MagicMock:
    uc = MagicMock()
    uc.execute = AsyncMock(return_value=[])
    return uc


@pytest.fixture
def repository() -> MagicMock:
    repo = MagicMock()
    low = make_opportunity(symbol="ETH", apy=150.0)
    high = make_opportunity(symbol="BTC", apy=380.0)
    repo.get_all = AsyncMock(return_value=[low, high])
    return repo


class TestEntryHook:
    async def test_offers_ranked_opportunities_after_scan(
        self, open_uc: MagicMock, repository: MagicMock
    ) -> None:
        scheduler = make_scheduler(open_uc, MagicMock(), repository, ExecutionState())
        await scheduler.run_once(send_alerts=False)
        open_uc.execute.assert_awaited_once()
        (ranked,) = open_uc.execute.await_args.args
        assert [o.symbol for o in ranked] == ["BTC", "ETH"]  # APY desc

    async def test_halted_state_skips_entries(
        self, open_uc: MagicMock, repository: MagicMock
    ) -> None:
        state = ExecutionState()
        state.halt()
        scheduler = make_scheduler(open_uc, MagicMock(), repository, state)
        await scheduler.run_once(send_alerts=False)
        open_uc.execute.assert_not_called()

    async def test_no_execution_layer_no_hook(self, repository: MagicMock) -> None:
        scheduler = make_scheduler(None, None, repository, None)
        await scheduler.run_once(send_alerts=False)  # must not raise

    async def test_entry_hook_failure_does_not_break_scan(
        self, open_uc: MagicMock, repository: MagicMock
    ) -> None:
        open_uc.execute.side_effect = RuntimeError("boom")
        scheduler = make_scheduler(open_uc, MagicMock(), repository, ExecutionState())
        await scheduler.run_once(send_alerts=False)  # must not raise


class TestPositionMonitor:
    async def test_monitor_runs_manage_use_case(self) -> None:
        manage = MagicMock()
        manage.execute = AsyncMock()
        scheduler = make_scheduler(None, manage, None, None)
        await scheduler._run_position_monitor()
        manage.execute.assert_awaited_once()

    async def test_monitor_swallows_errors(self) -> None:
        manage = MagicMock()
        manage.execute = AsyncMock(side_effect=RuntimeError("boom"))
        scheduler = make_scheduler(None, manage, None, None)
        await scheduler._run_position_monitor()  # must not raise

    async def test_monitor_noop_without_manage(self) -> None:
        scheduler = make_scheduler(None, None, None, None)
        await scheduler._run_position_monitor()
