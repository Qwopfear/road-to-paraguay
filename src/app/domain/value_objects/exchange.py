from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Exchange:
    name: str

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("Exchange name cannot be empty")
        object.__setattr__(self, "name", self.name.strip().lower())

    def __str__(self) -> str:
        return self.name.capitalize()

    def __repr__(self) -> str:
        return f"Exchange({self.name!r})"
