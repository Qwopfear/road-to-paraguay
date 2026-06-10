from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import structlog
from app.domain.entities.position import NeutralPosition
from app.domain.repositories.position_repository import PositionRepository
from app.domain.value_objects.position_status import PositionStatus

logger = structlog.get_logger(__name__)

_CREATE_TABLE = """
    CREATE TABLE IF NOT EXISTS positions (
        position_id TEXT PRIMARY KEY,
        status      TEXT NOT NULL,
        symbol      TEXT NOT NULL,
        data        TEXT NOT NULL,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    )
"""
_CREATE_IDX_STATUS = "CREATE INDEX IF NOT EXISTS idx_pos_status ON positions(status)"

_ACTIVE_STATUSES = (
    PositionStatus.OPENING.value,
    PositionStatus.OPEN.value,
    PositionStatus.CLOSING.value,
)


class SqlitePositionRepository(PositionRepository):
    """SQLite adapter for position state.

    The full entity is stored as a JSON snapshot (Decimals serialize as
    strings, so money round-trips exactly); status/symbol are denormalized
    columns for querying. Wraps blocking sqlite3 in asyncio.to_thread, same
    as SqliteHistoricalFundingRepository.
    """

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(_CREATE_TABLE)
        conn.execute(_CREATE_IDX_STATUS)
        return conn

    async def save(self, position: NeutralPosition) -> None:
        await asyncio.to_thread(self._save, position)

    def _save(self, position: NeutralPosition) -> None:
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO positions (position_id, status, symbol, data, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(position_id) DO UPDATE SET
                    status = excluded.status,
                    data = excluded.data,
                    updated_at = excluded.updated_at
                """,
                (
                    position.position_id,
                    position.status.value,
                    position.symbol,
                    position.model_dump_json(),
                    position.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    now,
                ),
            )
            conn.commit()
            logger.debug(
                "position_saved",
                position_id=position.position_id,
                status=position.status.value,
            )
        finally:
            conn.close()

    async def get(self, position_id: str) -> NeutralPosition | None:
        rows = await asyncio.to_thread(
            self._query, "WHERE position_id = ?", [position_id]
        )
        return rows[0] if rows else None

    async def get_by_status(self, *statuses: PositionStatus) -> list[NeutralPosition]:
        if not statuses:
            return []
        placeholders = ",".join("?" * len(statuses))
        return await asyncio.to_thread(
            self._query,
            f"WHERE status IN ({placeholders})",
            [s.value for s in statuses],
        )

    async def get_active(self) -> list[NeutralPosition]:
        placeholders = ",".join("?" * len(_ACTIVE_STATUSES))
        return await asyncio.to_thread(
            self._query, f"WHERE status IN ({placeholders})", list(_ACTIVE_STATUSES)
        )

    async def get_all(self) -> list[NeutralPosition]:
        return await asyncio.to_thread(self._query, "", [])

    def _query(self, where: str, params: list[str]) -> list[NeutralPosition]:
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT data FROM positions {where} ORDER BY created_at, position_id",  # noqa: S608
                params,
            ).fetchall()
        finally:
            conn.close()

        positions: list[NeutralPosition] = []
        for (data,) in rows:
            try:
                positions.append(NeutralPosition.model_validate_json(data))
            except ValueError:
                logger.error("position_row_unparseable", raw=data[:200])
        return positions
