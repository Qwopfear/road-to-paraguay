from __future__ import annotations

import structlog

logger = structlog.get_logger(__name__)


class ExecutionState:
    """Runtime halt switch for new entries (Telegram /halt and /resume).

    Halting blocks *new* positions only — monitoring and exits keep running,
    so existing exposure is still managed down. Distinct from
    EXECUTION_ENABLED, which gates whether the execution layer exists at all.
    """

    def __init__(self) -> None:
        self._halted = False

    @property
    def is_halted(self) -> bool:
        return self._halted

    def halt(self) -> None:
        self._halted = True
        logger.warning("execution_halted")

    def resume(self) -> None:
        self._halted = False
        logger.info("execution_resumed")
