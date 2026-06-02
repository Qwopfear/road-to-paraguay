from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Symbol:
    ticker: str

    def __post_init__(self) -> None:
        if not self.ticker or not self.ticker.strip():
            raise ValueError("Symbol ticker cannot be empty")
        object.__setattr__(self, "ticker", self.ticker.strip().upper())

    def __str__(self) -> str:
        return self.ticker

    def __repr__(self) -> str:
        return f"Symbol({self.ticker!r})"
