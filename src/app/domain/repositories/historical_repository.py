from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal


class HistoricalFundingRepository(ABC):
    """Port for reading and writing historical funding rate time-series."""

    @abstractmethod
    async def get_series(
        self,
        symbol: str,
        exchanges: list[str],
        since: datetime,
    ) -> dict[str, list[tuple[datetime, Decimal]]]:
        """Return per-exchange time-series for *symbol* since *since*.

        Result: {exchange_name: [(timestamp_utc, rate), ...]} sorted by ts asc.
        Missing exchanges are absent from the result dict.
        """
        ...

    @abstractmethod
    async def save_snapshot(
        self,
        rates: list[tuple[str, str, datetime, Decimal]],
    ) -> None:
        """Persist a batch of (symbol, exchange, ts, rate) rows.

        Uses INSERT OR IGNORE so re-running the same scan timestamp is safe.
        """
        ...
