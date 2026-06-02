from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.entities.alert import Alert
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository


class AlertStrategy(ABC):
    """Strategy interface for evaluating a funding opportunity and generating alerts.

    Each strategy encapsulates a single detection rule. Adding a new rule
    requires only a new subclass — no existing code changes.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable strategy name used in logs and alert metadata."""
        ...

    @property
    @abstractmethod
    def is_enabled(self) -> bool: ...

    @abstractmethod
    async def evaluate(
        self,
        opportunity: FundingOpportunity,
        repository: OpportunityRepository,
    ) -> Alert | None:
        """Return an Alert if conditions are met, None otherwise."""
        ...
