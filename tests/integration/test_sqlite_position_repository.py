"""Integration tests for SqlitePositionRepository (real SQLite, tmp dir)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.domain.entities.order import OrderFill, OrderSide
from app.domain.entities.position import NeutralPosition
from app.domain.value_objects.position_status import PositionStatus
from app.infrastructure.repositories.sqlite_position_repository import SqlitePositionRepository

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)


def make_fill(venue: str, side: OrderSide) -> OrderFill:
    return OrderFill(
        order_id=f"o-{venue}",
        venue=venue,
        symbol="BTC/USDT:USDT",
        side=side,
        amount=Decimal("0.008"),
        price=Decimal("50000.5"),
        fee_usd=Decimal("0.25"),
        filled_at=NOW,
    )


def make_position(symbol: str = "BTC", created_at: datetime = NOW) -> NeutralPosition:
    return NeutralPosition(
        symbol=symbol,
        long_venue="hyperliquid",
        short_venue="binance",
        notional_usd=Decimal("400.10"),
        entry_long_rate=Decimal("-0.0001"),
        entry_short_rate=Decimal("0.0003"),
        entry_apy=Decimal("250.5"),
        created_at=created_at,
    )


@pytest.fixture
def repo(tmp_path: Path) -> SqlitePositionRepository:
    return SqlitePositionRepository(tmp_path / "positions.db")


class TestSqlitePositionRepository:
    async def test_save_and_get_round_trip(self, repo: SqlitePositionRepository) -> None:
        position = make_position()
        await repo.save(position)
        loaded = await repo.get(position.position_id)
        assert loaded == position
        assert loaded is not None
        assert loaded.notional_usd == Decimal("400.10")  # Decimal exactness preserved

    async def test_get_missing_returns_none(self, repo: SqlitePositionRepository) -> None:
        assert await repo.get("nope") is None

    async def test_upsert_updates_status(self, repo: SqlitePositionRepository) -> None:
        position = make_position()
        await repo.save(position)
        opened = position.opened(
            make_fill("hyperliquid", OrderSide.BUY), make_fill("binance", OrderSide.SELL), NOW
        )
        await repo.save(opened)
        loaded = await repo.get(position.position_id)
        assert loaded is not None
        assert loaded.status is PositionStatus.OPEN
        assert loaded.long_fill == opened.long_fill
        assert len(await repo.get_all()) == 1

    async def test_get_by_status(self, repo: SqlitePositionRepository) -> None:
        opening = make_position("BTC")
        failed = make_position("ETH").failed("rejected", NOW)
        await repo.save(opening)
        await repo.save(failed)
        assert [p.symbol for p in await repo.get_by_status(PositionStatus.OPENING)] == ["BTC"]
        assert [p.symbol for p in await repo.get_by_status(PositionStatus.FAILED)] == ["ETH"]
        both = await repo.get_by_status(PositionStatus.OPENING, PositionStatus.FAILED)
        assert len(both) == 2

    async def test_get_by_status_empty_args(self, repo: SqlitePositionRepository) -> None:
        assert await repo.get_by_status() == []

    async def test_get_active_excludes_terminal(self, repo: SqlitePositionRepository) -> None:
        active = make_position("BTC")
        terminal = make_position("ETH").rolled_back("leg_b_failed", NOW)
        await repo.save(active)
        await repo.save(terminal)
        result = await repo.get_active()
        assert [p.symbol for p in result] == ["BTC"]

    async def test_oldest_first_ordering(self, repo: SqlitePositionRepository) -> None:
        newer = make_position("ETH", created_at=datetime(2026, 6, 11, tzinfo=timezone.utc))
        older = make_position("BTC", created_at=datetime(2026, 6, 9, tzinfo=timezone.utc))
        await repo.save(newer)
        await repo.save(older)
        assert [p.symbol for p in await repo.get_all()] == ["BTC", "ETH"]

    async def test_restart_round_trip(self, tmp_path: Path) -> None:
        """A new repository instance over the same file sees prior state."""
        db = tmp_path / "positions.db"
        position = make_position().opened(
            make_fill("hyperliquid", OrderSide.BUY), make_fill("binance", OrderSide.SELL), NOW
        )
        await SqlitePositionRepository(db).save(position)

        recovered = await SqlitePositionRepository(db).get_active()
        assert len(recovered) == 1
        assert recovered[0] == position

    async def test_corrupt_row_skipped(self, repo: SqlitePositionRepository) -> None:
        await repo.save(make_position())
        conn_path = repo._db_path  # noqa: SLF001
        import sqlite3

        conn = sqlite3.connect(conn_path)
        conn.execute(
            "INSERT INTO positions VALUES ('bad', 'open', 'X', 'not-json', '2026-01-01', '2026-01-01')"
        )
        conn.commit()
        conn.close()
        assert len(await repo.get_all()) == 1
