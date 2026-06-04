from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal


class HistoricalFundingRepository(ABC):
    """Port for reading historical funding rate time-series from persistent storage."""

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
