from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.application.use_cases.notify_alerts import NotifyAlertsUseCase
from app.domain.entities.alert import Alert, AlertSeverity, AlertType

pytestmark = pytest.mark.asyncio


def _alert(symbol: str, severity: AlertSeverity, apy: float) -> Alert:
    return Alert(
        alert_type=AlertType.SPREAD_THRESHOLD,
        severity=severity,
        opportunity_id=symbol,
        symbol=symbol,
        long_exchange="binance",
        short_exchange="bybit",
        spread_bps=20.0,
        apy=apy,
        message="test",
        strategy_name="spread_threshold",
    )


def _notifier() -> MagicMock:
    notifier = MagicMock()
    notifier.send_batch = AsyncMock()
    return notifier


async def test_caps_alerts_to_max() -> None:
    alerts = [_alert(f"S{i}", AlertSeverity.WARNING, apy=float(i)) for i in range(25)]
    notifier = _notifier()

    await NotifyAlertsUseCase(notifiers=[notifier], max_alerts=10).execute(alerts)

    notifier.send_batch.assert_called_once()
    sent = notifier.send_batch.call_args.args[0]
    assert len(sent) == 10


async def test_keeps_highest_priority_alerts() -> None:
    alerts = [
        _alert("LOW", AlertSeverity.INFO, apy=999.0),
        _alert("MID", AlertSeverity.WARNING, apy=10.0),
        _alert("TOP", AlertSeverity.CRITICAL, apy=1.0),
    ]
    notifier = _notifier()

    await NotifyAlertsUseCase(notifiers=[notifier], max_alerts=2).execute(alerts)

    sent = notifier.send_batch.call_args.args[0]
    symbols = [a.symbol for a in sent]
    # Severity dominates ranking: CRITICAL then WARNING, INFO dropped despite high APY.
    assert symbols == ["TOP", "MID"]


async def test_ties_broken_by_apy() -> None:
    alerts = [
        _alert("A", AlertSeverity.WARNING, apy=50.0),
        _alert("B", AlertSeverity.WARNING, apy=300.0),
        _alert("C", AlertSeverity.WARNING, apy=150.0),
    ]
    notifier = _notifier()

    await NotifyAlertsUseCase(notifiers=[notifier], max_alerts=2).execute(alerts)

    sent = notifier.send_batch.call_args.args[0]
    assert [a.symbol for a in sent] == ["B", "C"]


async def test_under_cap_sends_all() -> None:
    alerts = [_alert("A", AlertSeverity.WARNING, apy=10.0)]
    notifier = _notifier()

    await NotifyAlertsUseCase(notifiers=[notifier], max_alerts=10).execute(alerts)

    sent = notifier.send_batch.call_args.args[0]
    assert len(sent) == 1


async def test_empty_alerts_no_send() -> None:
    notifier = _notifier()

    await NotifyAlertsUseCase(notifiers=[notifier], max_alerts=10).execute([])

    notifier.send_batch.assert_not_called()
