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

_CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS funding_history (
        symbol      TEXT NOT NULL,
        exchange    TEXT NOT NULL,
        ts          TEXT NOT NULL,
        rate        REAL NOT NULL,
        fetched_at  TEXT NOT NULL,
        PRIMARY KEY (symbol, exchange, ts)
    )
"""
_CREATE_IDX_SYM  = "CREATE INDEX IF NOT EXISTS idx_sym  ON funding_history(symbol)"
_CREATE_IDX_EXCH = "CREATE INDEX IF NOT EXISTS idx_exch ON funding_history(exchange)"


def _parse_ts(raw: str) -> datetime | None:
    for fmt in _TS_FORMATS:
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


class SqliteHistoricalFundingRepository(HistoricalFundingRepository):
    """SQLite adapter for the funding_history table.

    Wraps blocking sqlite3 calls in asyncio.to_thread to keep the event loop free.
    Reads use a fresh read-only connection; writes open a read-write connection and
    create the schema automatically so the DB does not need to be pre-seeded.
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

    async def save_snapshot(
        self,
        rates: list[tuple[str, str, datetime, Decimal]],
    ) -> None:
        if not rates:
            return
        await asyncio.to_thread(self._write, rates)

    def _write(self, rates: list[tuple[str, str, datetime, Decimal]]) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
        except sqlite3.OperationalError as exc:
            logger.error("snapshot_db_open_failed", error=str(exc))
            return

        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(_CREATE_TABLE)
            conn.execute(_CREATE_IDX_SYM)
            conn.execute(_CREATE_IDX_EXCH)
            fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            rows = [
                (symbol, exchange, ts.strftime("%Y-%m-%dT%H:%M:%SZ"), float(rate), fetched_at)
                for symbol, exchange, ts, rate in rates
            ]
            conn.executemany("INSERT OR IGNORE INTO funding_history VALUES (?,?,?,?,?)", rows)
            conn.commit()
            logger.debug("snapshot_saved", points=len(rows))
        except sqlite3.Error as exc:
            logger.error("snapshot_save_failed", error=str(exc))
        finally:
            conn.close()
