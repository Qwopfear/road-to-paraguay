from __future__ import annotations

# Loris reports bare base symbols ("BTC"); ccxt unified perpetual symbols are
# "BASE/QUOTE:SETTLE". Quote/settle currency differs per venue.
_VENUE_QUOTE: dict[str, str] = {
    "binance": "USDT",
    "bybit": "USDT",
    "okx": "USDT",
    "hyperliquid": "USDC",
}
_DEFAULT_QUOTE = "USDT"


def to_ccxt_symbol(loris_symbol: str, venue: str) -> str:
    """Map a Loris base symbol to the venue's ccxt unified perpetual symbol.

    'BTC' on binance -> 'BTC/USDT:USDT'; on hyperliquid -> 'BTC/USDC:USDC'.
    """
    base = loris_symbol.strip().upper()
    if not base:
        raise ValueError("Empty symbol")
    quote = _VENUE_QUOTE.get(venue.strip().lower(), _DEFAULT_QUOTE)
    return f"{base}/{quote}:{quote}"
