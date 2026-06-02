from __future__ import annotations

import logging
from decimal import Decimal

import structlog
from httpx import AsyncClient, HTTPStatusError, RequestError, Response
from tenacity import (
    AsyncRetrying,
    RetryError,
    before_sleep_log,
    retry_if_exception_type,
    retry_if_not_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.application.dto.funding_dto import FundingOpportunityDTO
from app.application.interfaces.funding_provider import FundingProvider
from app.infrastructure.exceptions import (
    LorisAPIError,
    LorisAPIRateLimitError,
    LorisAPITimeoutError,
)

logger = structlog.get_logger(__name__)


class LorisAPIClient(FundingProvider):
    """Async HTTP client for the Loris Tools Funding API.

    GET /funding returns:
      {
        funding_rates: { exchange: { symbol: rate } },
        oi_rankings:   { symbol: rank },
        timestamp:     "YYYY-MM-DD HH:MM:SS"
      }

    For each symbol we find the best (long, short) exchange pair by maximising
    spread = short_rate - long_rate, which represents the net annualised funding
    income of a delta-neutral position.
    """

    FUNDING_ENDPOINT = "/funding"
    HEALTH_ENDPOINT = "/funding"

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        timeout_seconds: float = 10.0,
        max_retries: int = 3,
    ) -> None:
        headers = {"Accept": "application/json"}
        if api_key:
            headers["X-API-Key"] = api_key

        self._client = AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=timeout_seconds,
            follow_redirects=True,
        )
        self._max_retries = max_retries

    async def fetch_opportunities(self) -> list[FundingOpportunityDTO]:
        log = logger.bind(endpoint=self.FUNDING_ENDPOINT)

        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._max_retries),
                wait=wait_exponential(multiplier=1, min=1, max=30),
                retry=(
                    retry_if_exception_type((RequestError, LorisAPIError))
                    & retry_if_not_exception_type(LorisAPIRateLimitError)
                ),
                before_sleep=before_sleep_log(logger, logging.WARNING),  # type: ignore[arg-type]
                reraise=True,
            ):
                with attempt:
                    response = await self._client.get(self.FUNDING_ENDPOINT)
                    self._raise_for_status(response)
                    payload = response.json()
                    dtos = self._parse_opportunities(payload)
                    log.debug("funding_data_fetched", count=len(dtos))
                    return dtos

        except RetryError as exc:
            raise LorisAPIError("Exhausted retries fetching funding data") from exc
        except RequestError as exc:
            raise LorisAPITimeoutError(f"Request failed: {exc}") from exc

        return []

    async def health_check(self) -> bool:
        try:
            response = await self._client.get(self.HEALTH_ENDPOINT)
            return response.status_code == 200
        except Exception:
            logger.warning("loris_health_check_failed")
            return False

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "LorisAPIClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    @staticmethod
    def _parse_opportunities(payload: dict) -> list[FundingOpportunityDTO]:
        funding_rates: dict[str, dict[str, float]] = payload.get("funding_rates", {})
        oi_rankings: dict[str, int] = payload.get("oi_rankings", {})

        # Build symbol → {exchange: rate}
        symbol_rates: dict[str, dict[str, float]] = {}
        for exchange, rates in funding_rates.items():
            if not isinstance(rates, dict):
                continue
            for symbol, rate in rates.items():
                if not isinstance(rate, (int, float)):
                    continue
                symbol_rates.setdefault(symbol, {})[exchange] = float(rate)

        opportunities: list[FundingOpportunityDTO] = []
        for symbol, ex_rates in symbol_rates.items():
            if len(ex_rates) < 2:
                continue

            best_long_ex = min(ex_rates, key=lambda e: ex_rates[e])
            best_short_ex = max(ex_rates, key=lambda e: ex_rates[e])

            if best_long_ex == best_short_ex:
                continue

            long_rate = ex_rates[best_long_ex]
            short_rate = ex_rates[best_short_ex]
            spread = short_rate - long_rate

            if spread <= 0:
                continue

            opportunities.append(
                FundingOpportunityDTO(
                    symbol=symbol,
                    long_exchange=best_long_ex,
                    short_exchange=best_short_ex,
                    long_rate=Decimal(str(round(long_rate, 6))),
                    short_rate=Decimal(str(round(short_rate, 6))),
                    spread_bps=Decimal(str(round(spread * 100, 4))),
                    apy=Decimal(str(round(spread, 4))),
                    oi_rank=oi_rankings.get(symbol),
                )
            )

        return sorted(opportunities, key=lambda o: o.apy, reverse=True)

    @staticmethod
    def _raise_for_status(response: Response) -> None:
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After", "unknown")
            raise LorisAPIRateLimitError(
                f"Rate limited. Retry-After: {retry_after}",
                retry_after=retry_after,
            )
        try:
            response.raise_for_status()
        except HTTPStatusError as exc:
            if response.status_code >= 500:
                raise LorisAPIError(f"Server error {response.status_code}") from exc
            raise LorisAPIError(f"Client error {response.status_code}: {response.text}") from exc
