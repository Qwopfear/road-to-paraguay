from __future__ import annotations

# Rough liquidity ordering, least liquid first. Used to sequence legs:
# open the hard-to-fill leg first (the liquid venue completes the hedge),
# close in the reverse order. Unknown venues are treated as least liquid.
LESS_LIQUID_FIRST: tuple[str, ...] = ("hyperliquid", "okx", "bybit", "binance")


def liquidity_rank(venue: str) -> int:
    name = venue.lower()
    return LESS_LIQUID_FIRST.index(name) if name in LESS_LIQUID_FIRST else -1
