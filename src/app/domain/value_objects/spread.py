from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Spread:
    """Funding rate spread measured in basis points (1 bps = 0.01%)."""

    bps: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.bps, Decimal):
            object.__setattr__(self, "bps", Decimal(str(self.bps)))

    @classmethod
    def from_rates(cls, long_rate: Decimal, short_rate: Decimal) -> "Spread":
        spread_bps = (short_rate - long_rate) * Decimal("10000")
        return cls(bps=spread_bps)

    @property
    def as_percent(self) -> Decimal:
        return self.bps / Decimal("100")

    def exceeds(self, threshold_bps: Decimal) -> bool:
        return self.bps >= threshold_bps

    def __str__(self) -> str:
        return f"{self.bps:.2f} bps"
