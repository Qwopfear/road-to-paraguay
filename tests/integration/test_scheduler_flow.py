"""Integration tests for the full scan → alert → notify pipeline."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.application.services.alert_engine import AlertEngine
from app.application.use_cases.notify_alerts import NotifyAlertsUseCase
from app.application.use_cases.scan_funding import ScanFundingUseCase
from app.application.use_cases.strategies import (
    NewOpportunityStrategy,
    SpreadThresholdStrategy,
)
from app.domain.services.opportunity_service import OpportunityService
from app.infrastructure.repositories.in_memory_repository import InMemoryOpportunityRepository
from tests.fixtures.funding_data import make_dto, make_opportunity


@pytest.fixture
def repository() -> InMemoryOpportunityRepository:
    return InMemoryOpportunityRepository()


@pytest.fixture
def mock_provider() -> MagicMock:
    provider = MagicMock()
    provider.fetch_opportunities = AsyncMock(
        return_value=[
            make_dto(symbol="BTC", spread_bps=35.0, apy=382.0),
            make_dto(symbol="ETH", spread_bps=15.0, apy=150.0),
        ]
    )
    return provider


@pytest.fixture
def mock_notifier() -> MagicMock:
    notifier = MagicMock()
    notifier.send = AsyncMock()
    notifier.send_batch = AsyncMock()
    return notifier


async def test_full_scan_cycle_generates_alerts(
    repository: InMemoryOpportunityRepository,
    mock_provider: MagicMock,
    mock_notifier: MagicMock,
) -> None:
    service = OpportunityService(repository)
    engine = AlertEngine([
        SpreadThresholdStrategy(min_spread_bps=Decimal("20")),
        NewOpportunityStrategy(),
    ])
    scan = ScanFundingUseCase(
        provider=mock_provider,
        repository=repository,
        opportunity_service=service,
        alert_engine=engine,
    )
    notify = NotifyAlertsUseCase(notifiers=[mock_notifier])

    alerts = await scan.execute()
    await notify.execute(alerts)

    # BTC fires SpreadThreshold + NewOpportunity; ETH fires only NewOpportunity
    assert len(alerts) == 3
    mock_notifier.send_batch.assert_called_once()


async def test_scan_tracks_consecutive_appearances(
    repository: InMemoryOpportunityRepository,
    mock_provider: MagicMock,
) -> None:
    service = OpportunityService(repository)
    engine = AlertEngine([])
    scan = ScanFundingUseCase(
        provider=mock_provider,
        repository=repository,
        opportunity_service=service,
        alert_engine=engine,
    )

    await scan.execute()
    await scan.execute()

    btc = await repository.get("BTC:hyperliquid:binance")
    assert btc is not None
    assert btc.consecutive_count == 2


async def test_scan_detects_disappeared_opportunities(
    repository: InMemoryOpportunityRepository,
) -> None:
    # Pre-seed a stored opportunity that won't be in the next fetch
    await repository.save(make_opportunity(symbol="XRP"))

    provider = MagicMock()
    provider.fetch_opportunities = AsyncMock(
        return_value=[make_dto(symbol="BTC")]  # XRP is gone
    )

    service = OpportunityService(repository)
    engine = AlertEngine([])
    scan = ScanFundingUseCase(
        provider=provider,
        repository=repository,
        opportunity_service=service,
        alert_engine=engine,
    )

    await scan.execute()

    xrp = await repository.get("XRP:hyperliquid:binance")
    assert xrp is None  # removed


async def test_notify_sends_to_multiple_notifiers(
    repository: InMemoryOpportunityRepository,
    mock_provider: MagicMock,
) -> None:
    notifier_a = MagicMock()
    notifier_a.send_batch = AsyncMock()

    notifier_b = MagicMock()
    notifier_b.send_batch = AsyncMock()

    notify = NotifyAlertsUseCase(notifiers=[notifier_a, notifier_b])

    service = OpportunityService(repository)
    engine = AlertEngine([NewOpportunityStrategy()])
    scan = ScanFundingUseCase(
        provider=mock_provider,
        repository=repository,
        opportunity_service=service,
        alert_engine=engine,
    )

    alerts = await scan.execute()
    await notify.execute(alerts)

    notifier_a.send_batch.assert_called_once()
    notifier_b.send_batch.assert_called_once()


async def test_notifier_failure_does_not_crash_pipeline(
    repository: InMemoryOpportunityRepository,
    mock_provider: MagicMock,
) -> None:
    failing_notifier = MagicMock()
    failing_notifier.send_batch = AsyncMock(side_effect=RuntimeError("connection refused"))

    notify = NotifyAlertsUseCase(notifiers=[failing_notifier])

    service = OpportunityService(repository)
    engine = AlertEngine([NewOpportunityStrategy()])
    scan = ScanFundingUseCase(
        provider=mock_provider,
        repository=repository,
        opportunity_service=service,
        alert_engine=engine,
    )

    alerts = await scan.execute()
    # Should not raise
    await notify.execute(alerts)
