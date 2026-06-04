#!/usr/bin/env python3
"""
Fetch historical funding rates for every symbol (all exchanges in one call)
from the Loris Tools API and persist results in SQLite + CSV.

Usage:
    python scripts/fetch_historical.py [--concurrency N] [--output-dir DIR]

One API call per symbol with all exchanges included. Resumable: already-fetched
symbols are skipped. HTTP 429 responses trigger exponential back-off retry.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

BASE_URL = "https://api.loris.tools"
FUNDING_ENDPOINT = "/funding"
HISTORICAL_ENDPOINT = "/funding/historical"

DEFAULT_CONCURRENCY = 10
DEFAULT_OUTPUT_DIR = Path("data")

MAX_RETRIES = 6
BASE_BACKOFF = 1.5  # seconds


# ── DB helpers ────────────────────────────────────────────────────────────────

def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS funding_history (
            symbol      TEXT NOT NULL,
            exchange    TEXT NOT NULL,
            ts          TEXT NOT NULL,
            rate        REAL NOT NULL,
            fetched_at  TEXT NOT NULL,
            PRIMARY KEY (symbol, exchange, ts)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS fetch_log (
            symbol      TEXT NOT NULL PRIMARY KEY,
            status      TEXT NOT NULL,
            exchanges   INTEGER NOT NULL DEFAULT 0,
            points      INTEGER NOT NULL DEFAULT 0,
            fetched_at  TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sym  ON funding_history(symbol)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_exch ON funding_history(exchange)")
    conn.commit()
    return conn


def already_done(conn: sqlite3.Connection, symbol: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM fetch_log WHERE symbol=? AND status IN ('ok','empty')",
        (symbol,),
    ).fetchone()
    return row is not None


def log_result(
    conn: sqlite3.Connection,
    symbol: str,
    status: str,
    n_exchanges: int,
    points: int,
    fetched_at: str,
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO fetch_log VALUES (?,?,?,?,?)",
        (symbol, status, n_exchanges, points, fetched_at),
    )
    conn.commit()


def insert_points(
    conn: sqlite3.Connection,
    rows: list[tuple[str, str, str, float, str]],
) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO funding_history VALUES (?,?,?,?,?)",
        rows,
    )
    conn.commit()


# ── API helpers ───────────────────────────────────────────────────────────────

async def get_symbols_and_exchanges(
    client: httpx.AsyncClient,
) -> tuple[list[str], list[str]]:
    resp = await client.get(FUNDING_ENDPOINT, timeout=30.0)
    resp.raise_for_status()
    payload = resp.json()
    funding_rates: dict[str, dict] = payload.get("funding_rates", {})

    exchanges = sorted(funding_rates.keys())
    symbols: set[str] = set()
    for ex_data in funding_rates.values():
        if isinstance(ex_data, dict):
            symbols.update(ex_data.keys())

    return sorted(symbols), exchanges


async def fetch_symbol(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    symbol: str,
    exchanges: list[str],
) -> dict[str, list[dict]]:
    """Fetch all exchanges for one symbol; returns {exchange: [{t, y}, ...]}."""
    exchanges_param = ",".join(exchanges)
    backoff = BASE_BACKOFF

    for attempt in range(MAX_RETRIES):
        async with sem:
            resp = await client.get(
                HISTORICAL_ENDPOINT,
                params={"symbol": symbol, "exchanges": exchanges_param},
                timeout=30.0,
            )

        if resp.status_code == 429:
            retry_after = float(resp.headers.get("Retry-After", backoff))
            wait = max(retry_after, backoff)
            await asyncio.sleep(wait)
            backoff = min(backoff * 2, 60.0)
            continue

        resp.raise_for_status()
        return resp.json().get("series", {})

    raise RuntimeError(f"Exhausted retries for {symbol}")


# ── Main ──────────────────────────────────────────────────────────────────────

async def run(concurrency: int, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    db_path  = output_dir / "historical_funding.db"
    csv_path = output_dir / "historical_funding.csv"

    conn = init_db(db_path)

    csv_is_new = not csv_path.exists() or csv_path.stat().st_size == 0
    csv_fh = csv_path.open("a", newline="", encoding="utf-8")
    writer = csv.writer(csv_fh)
    if csv_is_new:
        writer.writerow(["symbol", "exchange", "timestamp", "funding_rate"])
        csv_fh.flush()

    async with httpx.AsyncClient(base_url=BASE_URL) as client:
        print("Discovering symbols and exchanges from /funding …", flush=True)
        symbols, exchanges = await get_symbols_and_exchanges(client)

    total      = len(symbols)
    sem        = asyncio.Semaphore(concurrency)
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    print(
        f"  {total:,} symbols  |  {len(exchanges)} exchanges per call\n"
        f"  Concurrency : {concurrency}  |  Max retries : {MAX_RETRIES}\n"
        f"  DB  : {db_path}\n"
        f"  CSV : {csv_path}\n",
        flush=True,
    )

    done = skipped = errors = total_points = 0

    # Process in chunks so we can flush progress regularly
    CHUNK = concurrency * 4

    async with httpx.AsyncClient(base_url=BASE_URL) as client:
        pending_symbols = [s for s in symbols if not already_done(conn, s)]
        skipped = total - len(pending_symbols)
        done    = skipped

        for chunk_start in range(0, len(pending_symbols), CHUNK):
            chunk = pending_symbols[chunk_start : chunk_start + CHUNK]

            tasks   = [fetch_symbol(client, sem, s, exchanges) for s in chunk]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            for symbol, result in zip(chunk, results):
                done += 1

                if isinstance(result, Exception):
                    errors += 1
                    log_result(conn, symbol, "error", 0, 0, fetched_at)
                    _print_progress(done, total, errors, skipped, symbol)
                    continue

                series: dict[str, list[dict]] = result
                db_rows: list[tuple[str, str, str, float, str]] = []
                csv_rows: list[list] = []

                for exchange, points in series.items():
                    for pt in points:
                        ts  = pt.get("t", "")
                        val = pt.get("y")
                        if ts and val is not None:
                            db_rows.append((symbol, exchange, ts, float(val), fetched_at))
                            csv_rows.append([symbol, exchange, ts, val])

                if db_rows:
                    insert_points(conn, db_rows)
                    writer.writerows(csv_rows)
                    csv_fh.flush()
                    total_points += len(db_rows)

                status = "ok" if db_rows else "empty"
                log_result(
                    conn, symbol, status,
                    len(series), len(db_rows), fetched_at,
                )
                _print_progress(done, total, errors, skipped, symbol)

    csv_fh.close()
    conn.close()

    print(
        f"\n\nFinished.\n"
        f"  Symbols processed      : {done - skipped:,}\n"
        f"  Total data rows stored : {total_points:,}\n"
        f"  Errors                 : {errors}\n"
        f"  Skipped (cached)       : {skipped}\n"
        f"  DB                     : {db_path}\n"
        f"  CSV                    : {csv_path}\n",
        flush=True,
    )


def _print_progress(done: int, total: int, errors: int, skipped: int, current: str) -> None:
    pct = done / total * 100 if total else 0
    print(
        f"\r  [{pct:5.1f}%] {done:>5,}/{total:,}  errors={errors}  "
        f"skipped={skipped}  current={current:<15}",
        end="",
        flush=True,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_CONCURRENCY,
        help=f"Max parallel requests (default: {DEFAULT_CONCURRENCY})",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Directory for DB and CSV (default: {DEFAULT_OUTPUT_DIR})",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    try:
        asyncio.run(run(args.concurrency, args.output_dir))
    except KeyboardInterrupt:
        print("\n\nInterrupted. Progress saved — re-run to resume.", file=sys.stderr)
        sys.exit(1)
