from __future__ import annotations

from enum import Enum


class PositionStatus(str, Enum):
    """Lifecycle of a delta-neutral position.

    OPENING     intent persisted, legs not (fully) filled yet
    OPEN        both legs filled, collecting funding
    CLOSING     exit triggered, close orders in flight
    CLOSED      both legs closed, realized PnL recorded
    FAILED      could not open (no leg filled) — terminal
    ROLLED_BACK leg A filled but leg B failed; leg A was emergency-closed — terminal
    """

    OPENING = "opening"
    OPEN = "open"
    CLOSING = "closing"
    CLOSED = "closed"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"

    @property
    def is_terminal(self) -> bool:
        return self in _TERMINAL

    @property
    def is_active(self) -> bool:
        """Position represents (potential) live exchange exposure."""
        return self in _ACTIVE

    def can_transition_to(self, new: PositionStatus) -> bool:
        return new in _TRANSITIONS.get(self, frozenset())


_TERMINAL = frozenset(
    {PositionStatus.CLOSED, PositionStatus.FAILED, PositionStatus.ROLLED_BACK}
)
_ACTIVE = frozenset(
    {PositionStatus.OPENING, PositionStatus.OPEN, PositionStatus.CLOSING}
)

# CLOSING -> OPEN covers a failed close attempt that leaves both legs intact;
# OPEN -> CLOSED covers reconciliation finding the legs already gone on-exchange.
_TRANSITIONS: dict[PositionStatus, frozenset[PositionStatus]] = {
    PositionStatus.OPENING: frozenset(
        {PositionStatus.OPEN, PositionStatus.FAILED, PositionStatus.ROLLED_BACK}
    ),
    PositionStatus.OPEN: frozenset({PositionStatus.CLOSING, PositionStatus.CLOSED}),
    PositionStatus.CLOSING: frozenset({PositionStatus.CLOSED, PositionStatus.OPEN}),
}
