"""Integration tests for SqliteHistoricalFundingRepository."""
from __future__ import annotations

import sqlite3
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.infrastructure.repositories.sqlite_historical_repository import (
    SqliteHistoricalFundingRepository,
)

_UTC = timezone.utc


def _init_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE funding_history (
            symbol      TEXT NOT NULL,
            exchange    TEXT NOT NULL,
            ts          TEXT NOT NULL,
            rate        REAL NOT NULL,
            fetched_at  TEXT NOT NULL,
            PRIMARY KEY (symbol, exchange, ts)
        )
    """)
    rows = [
        ("BTC", "hyperliquid", "2026-05-27T00:00:00Z", 0.0001, "2026-06-01T00:00:00Z"),
        ("BTC", "hyperliquid", "2026-05-27T01:00:00Z", 0.0001, "2026-06-01T00:00:00Z"),
        ("BTC", "hyperliquid", "2026-05-27T02:00:00Z", 0.0001, "2026-06-01T00:00:00Z"),
        ("BTC", "binance",     "2026-05-27T00:00:00Z", 0.0003, "2026-06-01T00:00:00Z"),
        ("BTC", "binance",     "2026-05-27T01:00:00Z", 0.0003, "2026-06-01T00:00:00Z"),
        ("BTC", "binance",     "2026-05-27T02:00:00Z", 0.0003, "2026-06-01T00:00:00Z"),
        # Old row — before the window
        ("BTC", "hyperliquid", "2026-05-20T00:00:00Z", 0.0005, "2026-06-01T00:00:00Z"),
        ("ETH", "bybit",       "2026-05-27T00:00:00Z", 0.0002, "2026-06-01T00:00:00Z"),
    ]
    conn.executemany(
        "INSERT INTO funding_history VALUES (?,?,?,?,?)",
        rows,
    )
    conn.commit()
    conn.close()


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    p = tmp_path / "test_historical.db"
    _init_db(p)
    return p


class TestGetSeries:
    async def test_returns_correct_exchanges(self, db_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(db_path)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["hyperliquid", "binance"], since)
        assert set(result.keys()) == {"hyperliquid", "binance"}

    async def test_correct_row_count(self, db_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(db_path)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["hyperliquid", "binance"], since)
        assert len(result["hyperliquid"]) == 3
        assert len(result["binance"]) == 3

    async def test_rates_are_decimal(self, db_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(db_path)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["binance"], since)
        for _ts, rate in result["binance"]:
            assert isinstance(rate, Decimal)

    async def test_timestamps_are_utc_aware(self, db_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(db_path)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["hyperliquid"], since)
        for ts, _ in result["hyperliquid"]:
            assert ts.tzinfo is not None

    async def test_since_filter_excludes_old_rows(self, db_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(db_path)
        # since = 2026-05-26 → the 2026-05-20 row should be excluded
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["hyperliquid"], since)
        timestamps = [ts for ts, _ in result["hyperliquid"]]
        assert all(ts >= since for ts in timestamps)

    async def test_exchange_filter(self, db_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(db_path)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        # Ask only for hyperliquid
        result = await repo.get_series("BTC", ["hyperliquid"], since)
        assert "binance" not in result
        assert "hyperliquid" in result

    async def test_unknown_symbol_returns_empty(self, db_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(db_path)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("UNKNOWN", ["hyperliquid"], since)
        assert result == {}

    async def test_missing_db_returns_empty(self, tmp_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(tmp_path / "nonexistent.db")
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["hyperliquid"], since)
        assert result == {}

    async def test_sorted_ascending_by_ts(self, db_path: Path) -> None:
        repo = SqliteHistoricalFundingRepository(db_path)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["hyperliquid"], since)
        pts = result["hyperliquid"]
        assert pts == sorted(pts, key=lambda x: x[0])

    async def test_unparseable_ts_row_skipped(self, tmp_path: Path) -> None:
        p = tmp_path / "bad_ts.db"
        conn = sqlite3.connect(p)
        conn.execute("""
            CREATE TABLE funding_history (
                symbol TEXT, exchange TEXT, ts TEXT, rate REAL, fetched_at TEXT,
                PRIMARY KEY (symbol, exchange, ts)
            )
        """)
        conn.execute(
            "INSERT INTO funding_history VALUES (?,?,?,?,?)",
            ("BTC", "binance", "not-a-date", 0.0003, "2026-06-01T00:00:00Z"),
        )
        conn.commit()
        conn.close()

        repo = SqliteHistoricalFundingRepository(p)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["binance"], since)
        # Row with unparseable timestamp is silently skipped
        assert result.get("binance", []) == []

    async def test_query_on_table_without_schema_returns_empty(self, tmp_path: Path) -> None:
        p = tmp_path / "empty.db"
        conn = sqlite3.connect(p)
        conn.execute("CREATE TABLE unrelated (id INTEGER)")
        conn.commit()
        conn.close()

        repo = SqliteHistoricalFundingRepository(p)
        since = datetime(2026, 5, 26, 0, 0, 0, tzinfo=_UTC)
        result = await repo.get_series("BTC", ["binance"], since)
        assert result == {}


class TestSaveSnapshot:
    async def test_saves_rows_and_roundtrips(self, tmp_path: Path) -> None:
        p = tmp_path / "live.db"
        repo = SqliteHistoricalFundingRepository(p)
        ts = datetime(2026, 6, 5, 12, 0, 0, tzinfo=_UTC)

        await repo.save_snapshot([
            ("BTC", "hyperliquid", ts, Decimal("0.0001")),
            ("BTC", "binance",     ts, Decimal("0.0003")),
        ])

        result = await repo.get_series("BTC", ["hyperliquid", "binance"], datetime(2026, 6, 1, tzinfo=_UTC))
        assert set(result.keys()) == {"hyperliquid", "binance"}
        assert len(result["hyperliquid"]) == 1
        assert result["hyperliquid"][0][1] == Decimal("0.0001")

    async def test_creates_db_if_not_exists(self, tmp_path: Path) -> None:
        p = tmp_path / "subdir" / "new.db"
        repo = SqliteHistoricalFundingRepository(p)
        ts = datetime(2026, 6, 5, 12, 0, 0, tzinfo=_UTC)
        await repo.save_snapshot([("ETH", "bybit", ts, Decimal("0.0002"))])
        assert p.exists()

    async def test_duplicate_rows_ignored(self, tmp_path: Path) -> None:
        p = tmp_path / "dup.db"
        repo = SqliteHistoricalFundingRepository(p)
        ts = datetime(2026, 6, 5, 12, 0, 0, tzinfo=_UTC)
        row = ("BTC", "binance", ts, Decimal("0.0003"))

        await repo.save_snapshot([row])
        await repo.save_snapshot([row])  # second write, same key

        result = await repo.get_series("BTC", ["binance"], datetime(2026, 6, 1, tzinfo=_UTC))
        assert len(result["binance"]) == 1

    async def test_empty_list_is_noop(self, tmp_path: Path) -> None:
        p = tmp_path / "noop.db"
        repo = SqliteHistoricalFundingRepository(p)
        await repo.save_snapshot([])
        assert not p.exists()
