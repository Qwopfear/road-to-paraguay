from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import structlog

from app.domain.repositories.historical_repository import HistoricalFundingRepository

logger = structlog.get_logger(__name__)

_TS_FORMATS = (
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%S.%f",
)


def _parse_ts(raw: str) -> datetime | None:
    for fmt in _TS_FORMATS:
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


class SqliteHistoricalFundingRepository(HistoricalFundingRepository):
    """Read-only SQLite adapter for the funding_history table.

    Wraps blocking sqlite3 calls in asyncio.to_thread to keep the event loop free.
    Opens a fresh read-only connection per call (safe and cheap with WAL mode).
    """

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)

    async def get_series(
        self,
        symbol: str,
        exchanges: list[str],
        since: datetime,
    ) -> dict[str, list[tuple[datetime, Decimal]]]:
        return await asyncio.to_thread(self._query, symbol, exchanges, since)

    def _query(
        self,
        symbol: str,
        exchanges: list[str],
        since: datetime,
    ) -> dict[str, list[tuple[datetime, Decimal]]]:
        result: dict[str, list[tuple[datetime, Decimal]]] = {}

        if not self._db_path.exists():
            logger.warning("historical_db_not_found", path=str(self._db_path))
            return result

        try:
            uri = f"file:{self._db_path}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        except sqlite3.OperationalError as exc:
            logger.error("historical_db_open_failed", error=str(exc))
            return result

        try:
            # Date-prefix comparison is format-agnostic: both "2026-05-26T…" and
            # "2026-05-26 …" sort correctly against a plain "YYYY-MM-DD" prefix.
            since_prefix = since.strftime("%Y-%m-%d")
            placeholders = ",".join("?" * len(exchanges))
            rows = conn.execute(
                f"""
                SELECT exchange, ts, rate
                FROM funding_history
                WHERE symbol = ?
                  AND exchange IN ({placeholders})
                  AND ts >= ?
                ORDER BY exchange, ts
                """,
                [symbol, *exchanges, since_prefix],
            ).fetchall()
        except sqlite3.OperationalError as exc:
            logger.error("historical_db_query_failed", error=str(exc), symbol=symbol)
            return result
        finally:
            conn.close()

        for exchange, ts_raw, rate_raw in rows:
            ts = _parse_ts(ts_raw)
            if ts is None:
                logger.warning("historical_unparseable_ts", raw=ts_raw)
                continue
            result.setdefault(exchange, []).append((ts, Decimal(str(rate_raw))))

        logger.debug(
            "historical_series_loaded",
            symbol=symbol,
            exchanges=exchanges,
            total_points=sum(len(v) for v in result.values()),
        )
        return result
