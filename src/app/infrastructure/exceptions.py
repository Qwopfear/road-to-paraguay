from __future__ import annotations


class FundingMonitorError(Exception):
    """Base exception for all application errors."""


class LorisAPIError(FundingMonitorError):
    """Raised when the Loris API returns an unexpected response."""


class LorisAPITimeoutError(LorisAPIError):
    """Raised on network timeout or connectivity failure."""


class LorisAPIRateLimitError(LorisAPIError):
    """Raised when the API rate limit is hit (HTTP 429)."""

    def __init__(self, message: str, retry_after: str = "unknown") -> None:
        super().__init__(message)
        self.retry_after = retry_after


class NotificationError(FundingMonitorError):
    """Raised when a notification cannot be delivered."""


class ConfigurationError(FundingMonitorError):
    """Raised on invalid or missing configuration at startup."""


class RepositoryError(FundingMonitorError):
    """Raised on storage operation failures."""
