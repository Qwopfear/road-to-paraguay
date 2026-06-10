from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.entities.position import NeutralPosition
from app.domain.value_objects.position_status import PositionStatus


class PositionRepository(ABC):
    """Port for persisting position state.

    The intent record is written *before* any order is sent, so a crash can
    never leave untracked exchange exposure.
    """

    @abstractmethod
    async def save(self, position: NeutralPosition) -> None:
        """Insert or update (upsert by position_id)."""
        ...

    @abstractmethod
    async def get(self, position_id: str) -> NeutralPosition | None: ...

    @abstractmethod
    async def get_by_status(self, *statuses: PositionStatus) -> list[NeutralPosition]:
        """Positions in any of *statuses*, oldest first."""
        ...

    @abstractmethod
    async def get_active(self) -> list[NeutralPosition]:
        """Positions that may hold live exchange exposure (OPENING/OPEN/CLOSING)."""
        ...

    @abstractmethod
    async def get_all(self) -> list[NeutralPosition]: ...
