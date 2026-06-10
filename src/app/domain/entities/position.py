from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from app.domain.entities.order import OrderFill
from app.domain.value_objects.position_status import PositionStatus
from pydantic import BaseModel, Field, model_validator


class NeutralPosition(BaseModel):
    """Delta-neutral pair of perpetual legs: long cheap funding, short expensive.

    Immutable — every state change produces a new instance via the transition
    helpers, which enforce the PositionStatus state machine.
    """

    model_config = {"frozen": True}

    position_id: str = Field(default_factory=lambda: uuid4().hex)
    symbol: str  # Loris symbol, e.g. "BTC"
    long_venue: str
    short_venue: str
    notional_usd: Decimal = Field(gt=0, description="Target notional per leg")
    entry_long_rate: Decimal
    entry_short_rate: Decimal
    entry_apy: Decimal
    status: PositionStatus = PositionStatus.OPENING
    long_fill: OrderFill | None = None
    short_fill: OrderFill | None = None
    created_at: datetime
    opened_at: datetime | None = None
    closed_at: datetime | None = None
    realized_pnl_usd: Decimal | None = None
    close_reason: str | None = None

    @model_validator(mode="after")
    def _validate(self) -> NeutralPosition:
        if self.long_venue.lower() == self.short_venue.lower():
            raise ValueError("Long and short venues must differ")
        if self.status is PositionStatus.OPEN and (
            self.long_fill is None or self.short_fill is None
        ):
            raise ValueError("OPEN position requires both leg fills")
        return self

    @property
    def is_active(self) -> bool:
        return self.status.is_active

    def _transition(self, new_status: PositionStatus, **updates: object) -> NeutralPosition:
        if not self.status.can_transition_to(new_status):
            raise ValueError(
                f"Illegal position transition {self.status.value} -> {new_status.value}"
            )
        return self.model_copy(update={"status": new_status, **updates})

    def opened(
        self, long_fill: OrderFill, short_fill: OrderFill, now: datetime
    ) -> NeutralPosition:
        return self._transition(
            PositionStatus.OPEN,
            long_fill=long_fill,
            short_fill=short_fill,
            opened_at=now,
        )

    def closing(self) -> NeutralPosition:
        return self._transition(PositionStatus.CLOSING)

    def closed(self, realized_pnl_usd: Decimal, reason: str, now: datetime) -> NeutralPosition:
        return self._transition(
            PositionStatus.CLOSED,
            realized_pnl_usd=realized_pnl_usd,
            close_reason=reason,
            closed_at=now,
        )

    def reopened(self) -> NeutralPosition:
        """A close attempt failed with both legs intact — back to OPEN."""
        return self._transition(PositionStatus.OPEN)

    def failed(self, reason: str, now: datetime) -> NeutralPosition:
        return self._transition(PositionStatus.FAILED, close_reason=reason, closed_at=now)

    def rolled_back(
        self, reason: str, now: datetime, realized_pnl_usd: Decimal | None = None
    ) -> NeutralPosition:
        return self._transition(
            PositionStatus.ROLLED_BACK,
            close_reason=reason,
            closed_at=now,
            realized_pnl_usd=realized_pnl_usd,
        )

    def __str__(self) -> str:
        return (
            f"{self.symbol} | long {self.long_venue} / short {self.short_venue} "
            f"| ${self.notional_usd:.0f} | {self.status.value}"
        )
