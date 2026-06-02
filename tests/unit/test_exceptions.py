"""Unit tests for custom exception hierarchy."""
from __future__ import annotations

from app.infrastructure.exceptions import (
    ConfigurationError,
    FundingMonitorError,
    LorisAPIError,
    LorisAPIRateLimitError,
    LorisAPITimeoutError,
    NotificationError,
    RepositoryError,
)


def test_exception_hierarchy() -> None:
    assert issubclass(LorisAPIError, FundingMonitorError)
    assert issubclass(LorisAPITimeoutError, LorisAPIError)
    assert issubclass(LorisAPIRateLimitError, LorisAPIError)
    assert issubclass(NotificationError, FundingMonitorError)
    assert issubclass(ConfigurationError, FundingMonitorError)
    assert issubclass(RepositoryError, FundingMonitorError)


def test_rate_limit_error_stores_retry_after() -> None:
    exc = LorisAPIRateLimitError("rate limited", retry_after="30")
    assert exc.retry_after == "30"


def test_rate_limit_error_default_retry_after() -> None:
    exc = LorisAPIRateLimitError("rate limited")
    assert exc.retry_after == "unknown"
