"""Integration tests for the Loris API client (uses respx to mock HTTP)."""
from __future__ import annotations

import httpx
import pytest
import respx

from app.infrastructure.clients.loris_api import LorisAPIClient
from app.infrastructure.exceptions import LorisAPIError, LorisAPIRateLimitError

BASE_URL = "https://api.loris.tools"

MOCK_RESPONSE = {
    "funding_rates": {
        "hyperliquid": {"BTC": -0.15, "ETH": -0.10},
        "binance": {"BTC": 0.35, "ETH": 0.20},
        "bybit": {"BTC": -0.05},
    },
    "oi_rankings": {"BTC": 1, "ETH": 2},
    "timestamp": "2026-06-02 12:00:00",
}


@respx.mock
async def test_fetch_opportunities_returns_dtos() -> None:
    respx.get(f"{BASE_URL}/funding").mock(
        return_value=httpx.Response(200, json=MOCK_RESPONSE)
    )

    client = LorisAPIClient(base_url=BASE_URL)
    dtos = await client.fetch_opportunities()
    await client.close()

    assert len(dtos) == 2
    btc = next(d for d in dtos if d.symbol == "BTC")
    # best long: hyperliquid (-0.15), best short: binance (0.35)
    assert btc.long_exchange == "hyperliquid"
    assert btc.short_exchange == "binance"
    assert btc.long_rate < 0
    assert btc.short_rate > 0
    assert btc.spread_bps > 0
    assert btc.apy > 0
    assert btc.oi_rank == 1


@respx.mock
async def test_opportunities_sorted_by_apy_descending() -> None:
    respx.get(f"{BASE_URL}/funding").mock(
        return_value=httpx.Response(200, json=MOCK_RESPONSE)
    )

    client = LorisAPIClient(base_url=BASE_URL)
    dtos = await client.fetch_opportunities()
    await client.close()

    apys = [d.apy for d in dtos]
    assert apys == sorted(apys, reverse=True)


@respx.mock
async def test_fetch_opportunities_skips_single_exchange_symbols() -> None:
    payload = {
        "funding_rates": {"binance": {"ONLY_HERE": 1.0}},
        "oi_rankings": {},
        "timestamp": "2026-06-02 12:00:00",
    }
    respx.get(f"{BASE_URL}/funding").mock(
        return_value=httpx.Response(200, json=payload)
    )

    client = LorisAPIClient(base_url=BASE_URL)
    dtos = await client.fetch_opportunities()
    await client.close()

    assert dtos == []


@respx.mock
async def test_client_raises_on_rate_limit() -> None:
    respx.get(f"{BASE_URL}/funding").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "30"})
    )

    client = LorisAPIClient(base_url=BASE_URL, max_retries=1)
    with pytest.raises(LorisAPIRateLimitError):
        await client.fetch_opportunities()
    await client.close()


@respx.mock
async def test_client_raises_on_server_error_after_retries() -> None:
    respx.get(f"{BASE_URL}/funding").mock(
        return_value=httpx.Response(500, text="Internal Server Error")
    )

    client = LorisAPIClient(base_url=BASE_URL, max_retries=1)
    with pytest.raises(LorisAPIError):
        await client.fetch_opportunities()
    await client.close()


@respx.mock
async def test_health_check_returns_true_on_200() -> None:
    respx.get(f"{BASE_URL}/funding").mock(
        return_value=httpx.Response(200, json=MOCK_RESPONSE)
    )

    client = LorisAPIClient(base_url=BASE_URL)
    assert await client.health_check() is True
    await client.close()


@respx.mock
async def test_health_check_returns_false_on_error() -> None:
    respx.get(f"{BASE_URL}/funding").mock(
        return_value=httpx.Response(503)
    )

    client = LorisAPIClient(base_url=BASE_URL)
    assert await client.health_check() is False
    await client.close()


@respx.mock
async def test_api_key_sent_in_header() -> None:
    route = respx.get(f"{BASE_URL}/funding").mock(
        return_value=httpx.Response(200, json=MOCK_RESPONSE)
    )

    client = LorisAPIClient(base_url=BASE_URL, api_key="test-key-123")
    await client.fetch_opportunities()
    await client.close()

    assert route.called
    request = route.calls.last.request
    assert request.headers.get("X-API-Key") == "test-key-123"
