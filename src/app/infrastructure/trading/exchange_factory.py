from __future__ import annotations

from typing import Any

import structlog
from app.application.interfaces.trading_exchange import TradingExchange
from app.infrastructure.config.settings import ExecutionMode, Settings
from app.infrastructure.trading.ccxt_exchange import CcxtExchange
from app.infrastructure.trading.paper_exchange import PaperExchange

logger = structlog.get_logger(__name__)

# Venue name -> ccxt exchange id (binance perpetuals live on binanceusdm).
_CCXT_IDS: dict[str, str] = {
    "binance": "binanceusdm",
    "bybit": "bybit",
    "okx": "okx",
    "hyperliquid": "hyperliquid",
}


class ExchangeFactory:
    """Builds one TradingExchange per allowlisted venue from settings.

    EXECUTION_MODE selects everything at once: paper wraps public market data
    in simulated fills; testnet uses the *_TESTNET_* credential slot with ccxt
    sandbox mode; live uses the live slot. Flipping testnet -> live therefore
    requires no other change.
    """

    def __init__(self, settings: Settings, ccxt_module: Any | None = None) -> None:  # noqa: ANN401
        self._settings = settings
        if ccxt_module is None:  # pragma: no cover - exercised in real runs only
            import ccxt.async_support as ccxt_async

            ccxt_module = ccxt_async
        self._ccxt = ccxt_module

    def build(self) -> dict[str, TradingExchange]:
        venues: dict[str, TradingExchange] = {}
        for raw in self._settings.tradeable_exchanges:
            venue = raw.strip().lower()
            if venue not in _CCXT_IDS:
                logger.warning("venue_not_supported_for_execution", venue=venue)
                continue
            venues[venue] = self._build_venue(venue)
        logger.info(
            "exchanges_built",
            mode=self._settings.execution_mode.value,
            venues=sorted(venues),
        )
        return venues

    def _build_venue(self, venue: str) -> TradingExchange:
        mode = self._settings.execution_mode
        if mode is ExecutionMode.PAPER:
            # Public (credential-less) client supplies real prices/funding.
            data_source = CcxtExchange(venue, self._make_client(venue, {}))
            return PaperExchange(venue, data_source=data_source)

        config = self._credentials(venue, testnet=mode is ExecutionMode.TESTNET)
        client = self._make_client(venue, config)
        if mode is ExecutionMode.TESTNET:
            client.set_sandbox_mode(True)
        return CcxtExchange(venue, client)

    def _make_client(self, venue: str, config: dict[str, Any]) -> Any:  # noqa: ANN401
        exchange_class = getattr(self._ccxt, _CCXT_IDS[venue])
        return exchange_class({"options": {"defaultType": "swap"}, **config})

    def _credentials(self, venue: str, testnet: bool) -> dict[str, Any]:
        s = self._settings
        slot = "testnet" if testnet else "live"
        creds: dict[str, dict[str, Any]] = {
            "binance": {
                "apiKey": s.binance_testnet_api_key if testnet else s.binance_api_key,
                "secret": s.binance_testnet_api_secret if testnet else s.binance_api_secret,
            },
            "bybit": {
                "apiKey": s.bybit_testnet_api_key if testnet else s.bybit_api_key,
                "secret": s.bybit_testnet_api_secret if testnet else s.bybit_api_secret,
            },
            "okx": {
                "apiKey": s.okx_testnet_api_key if testnet else s.okx_api_key,
                "secret": s.okx_testnet_api_secret if testnet else s.okx_api_secret,
                "password": s.okx_testnet_api_password if testnet else s.okx_api_password,
            },
            "hyperliquid": {
                "walletAddress": (
                    s.hyperliquid_testnet_wallet_address if testnet
                    else s.hyperliquid_wallet_address
                ),
                "privateKey": (
                    s.hyperliquid_testnet_private_key if testnet
                    else s.hyperliquid_private_key
                ),
            },
        }
        config = creds[venue]
        missing = [key for key, value in config.items() if not value]
        if missing:
            raise ValueError(
                f"Missing {slot} credentials for {venue}: {', '.join(missing)} "
                f"(see .env.example)"
            )
        return config
