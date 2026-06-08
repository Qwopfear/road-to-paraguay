from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.entities.alert import Alert


class Notifier(ABC):
    """Port for sending notifications through any channel (Telegram, Slack, etc.)."""

    @abstractmethod
    async def send(self, alert: Alert) -> None: ...

    @abstractmethod
    async def send_batch(self, alerts: list[Alert]) -> None: ...

    @abstractmethod
    async def send_text(self, text: str) -> None: ...

    @abstractmethod
    async def send_html(self, html: str) -> None: ...

    @abstractmethod
    async def health_check(self) -> bool: ...
