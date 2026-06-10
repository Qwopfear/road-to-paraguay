# Implementation Plan: Automated Delta-Neutral Funding Execution

Status: **implemented** (Phases 0–6, 2026-06-10). Phase 7 (rollout: paper → testnet → live)
is operational and driven entirely by `EXECUTION_ENABLED` / `EXECUTION_MODE` in `.env`.
Full implementation reference (file inventory, safety model, config, runbook, known
limitations): [automated-execution-implementation.md](automated-execution-implementation.md).

## 1. Goal & scope

When a qualified funding opportunity is detected, the system automatically opens **two
offsetting perpetual positions** — long on the cheap-funding venue, short on the
expensive one — of equal notional (delta-neutral), holds to collect funding, and
**auto-closes** when the funding edge compresses/flips or the legs drift past a
stop-loss.

Decisions captured from the design discussion:

- **Execution mode:** fully automated (no human confirm step).
- **Exchange API:** `ccxt` unified async (`ccxt.async_support`).
- **Venues:** Binance, Bybit, OKX, Hyperliquid — config-driven so any ccxt venue works,
  with tighter caps applied to smaller / less-liquid venues.
- **Exit policy:** close on funding compression/flip **and** stop-loss on leg drift.
- **Rollout:** start on **testnets**, swap to live must be a **single flag flip**
  (`EXECUTION_MODE`) with zero code changes.

The current application is **read-only** (Loris → Telegram alerts). This feature adds a
real-money **execution layer** alongside it without modifying the existing
scan / alert / digest pipeline.

## 2. Safety model (drives most of the design)

This handles real money, so four concerns dominate:

1. **Leg risk (non-atomic fills).** Opening two legs is not atomic. If leg A fills and
   leg B fails, you hold naked directional exposure. `OpenPositionUseCase` must **roll
   back**: on any leg failure, immediately market-close the filled leg and mark the
   attempt `ROLLED_BACK`. Place the harder-to-fill / less-liquid leg **first** so the
   easy leg completes the hedge.
2. **Restart safety.** If the process dies with positions open, it must not "forget"
   real exposure. Positions are **persisted to SQLite before** orders are sent (intent
   record), and on startup a **reconciliation** step compares the DB against actual
   exchange positions.
3. **Reconciliation / external changes.** Positions can be liquidated or closed manually
   on the exchange. The monitor loop detects divergence and updates state (or re-hedges /
   alerts).
4. **Kill switch + caps.** Global `EXECUTION_ENABLED` flag (default **off**), max
   concurrent positions, max total deployed notional, per-venue notional caps, and a
   Telegram `/halt` command that stops new entries immediately.

## 3. Rollout & the testnet → live swap

A single setting governs everything:

```
EXECUTION_MODE = paper | testnet | live      # default: paper
```

- **paper** — full pipeline, simulated fills (no exchange creds needed). Proves sizing,
  rollback, persistence, exit logic, and PnL math with zero risk.
- **testnet** — real orders against each venue's sandbox (ccxt `set_sandbox_mode(True)`),
  using the `*_TESTNET_*` credential set.
- **live** — real orders against production, using the live credential set.

**Why the swap is smooth:** testnet and live credentials live in **separate env slots**,
so going live is *only* flipping `EXECUTION_MODE=testnet` → `live`. No key re-pasting,
no code edits. The `ExchangeFactory` reads `EXECUTION_MODE`, selects the matching
credential set, and toggles ccxt sandbox mode — every venue switches together.

Recommended sequence: `paper` (validate math) → `testnet` (validate real order
plumbing + rollback) → `live` small size (watch first trades) → scale caps.

## 4. Architecture (Clean Architecture — mirrors existing layout)

```
domain/
  entities/
    position.py              NeutralPosition (legs, size, entry rates, status, pnl)
    order.py                 OrderRequest / OrderFill value objects
  value_objects/
    position_status.py       OPENING|OPEN|CLOSING|CLOSED|FAILED|ROLLED_BACK
    venue_symbol.py          Loris symbol <-> per-venue ccxt symbol mapping
  services/
    position_sizer.py        pure: capital, leverage, caps, venue min-notional/precision -> size
    exit_policy.py           pure: live funding + leg drift -> SHOULD_CLOSE? + reason
    execution_policy.py      pure: does an opportunity qualify? (allowlist, APY floor, dedupe, caps)
  repositories/
    position_repository.py   interface

application/
  interfaces/
    trading_exchange.py      PORT: markets(), balance(), funding_rate(),
                             place_market_order(), position(), close_position()
  use_cases/
    open_position.py         OpenPositionUseCase  (size -> leg A -> leg B -> rollback on fail -> persist)
    manage_positions.py      ManagePositionsUseCase (monitor open positions, apply exit_policy, close)
    reconcile_positions.py   ReconcilePositionsUseCase (startup + periodic state sync)

infrastructure/
  trading/
    ccxt_exchange.py         CcxtExchange adapter implements TradingExchange
    exchange_factory.py      builds configured venues from settings (mode, keys, sandbox, hyperliquid wallet)
    symbol_mapper.py         normalize Loris symbols -> ccxt unified symbols, validate on both venues
  repositories/
    sqlite_position_repository.py
  notifications/
    formatters.py            + open/close/rollback/pnl/halt messages
    telegram_commands.py     + /positions /close <id> /halt /resume /pnl

scheduler/
  funding_scheduler.py       + position_monitor job; execution hook after scan
```

Design rules (consistent with the existing codebase):

- Sizing, exit, and qualification are **pure functions** — no I/O, fully unit-testable
  (preserves the 90%+ coverage discipline).
- All exchange I/O hides behind the `TradingExchange` port; use cases never import
  `ccxt` — same dependency-inversion rule already used for `FundingProvider`.

## 5. Execution flow

### Entry (hooked into the scan cycle, or a dedicated execution job)

1. Scan produces ranked opportunities (existing pipeline, unchanged).
2. `ExecutionPolicy` filters: both legs in `tradeable_exchanges` allowlist, APY >=
   `EXECUTION_MIN_APY`, symbol not already held, concurrent/notional caps not exceeded,
   venue liquidity (OI rank) acceptable.
3. **Re-validate live:** fetch the *actual* funding rate + order book for the chosen
   pair from each venue via ccxt (do not trust Loris numbers for the trade decision);
   confirm net edge survives **fees + slippage**.
4. `PositionSizer` computes equal-notional size honoring both venues' min-notional /
   precision / leverage (use the more restrictive of the two).
5. Persist `OPENING` intent -> place leg A -> place leg B -> on success persist `OPEN`
   with fills; **on leg-B failure, market-close leg A, persist `ROLLED_BACK`, alert.**
6. Telegram: "Opened SYMBOL · long X @ … / short Y @ … · size · expected funding/day."

### Lifecycle (new `position_monitor` scheduler job, e.g. every 120s)

1. Load `OPEN` positions; for each, fetch live funding + both leg marks/positions.
2. `ExitPolicy`: close if net funding <= `EXIT_MIN_FUNDING_BPS` (compressed/flipped)
   **or** inter-leg drift / unrealized loss >= `STOP_LOSS_BPS`.
3. Close: market-close both legs (reverse order vs open), persist `CLOSED` with realized
   PnL, alert with funding collected vs fees.
4. Reconcile: if exchange shows a leg already gone (liquidated/manual), handle + alert.

## 6. Configuration additions

See `.env.example` for the full credential and parameter block. Summary:

- **Master controls:** `EXECUTION_ENABLED` (default false), `EXECUTION_MODE`
  (paper|testnet|live).
- **Risk:** `EXECUTION_MIN_APY`, `CAPITAL_PER_POSITION_USD`, `LEVERAGE`,
  `MAX_CONCURRENT_POSITIONS`, `MAX_TOTAL_NOTIONAL_USD`, `PER_VENUE_MAX_NOTIONAL_USD`,
  `MAX_SLIPPAGE_BPS`.
- **Exit:** `EXIT_MIN_FUNDING_BPS`, `STOP_LOSS_BPS`, `POSITION_MONITOR_INTERVAL_SECONDS`.
- **Persistence:** `POSITION_DB_PATH`.
- **Credentials:** separate testnet and live slots per venue (Binance, Bybit, OKX,
  Hyperliquid). Reuses existing `tradeable_exchanges` allowlist.

## 7. Phasing (each phase independently testable, TDD)

- **Phase 0 — Deps & port.** Add `ccxt` (+ `eth-account` for Hyperliquid) to Poetry.
  Define `TradingExchange` port + domain entities/VOs. *Tests: entity validation, status
  transitions.*
- **Phase 1 — Sizing & policies (pure domain).** `PositionSizer`, `ExitPolicy`,
  `ExecutionPolicy`. *Tests: sub-min-notional, precision rounding, cap exhaustion,
  funding flip, stop-loss trigger.* No I/O — zero real-money risk.
- **Phase 2 — ccxt adapter + symbol mapper + factory.** `CcxtExchange`, `symbol_mapper`,
  paper/testnet/live mode selection. *Tests: ccxt sandbox/testnet + mocked clients.*
- **Phase 3 — Persistence.** `SqlitePositionRepository`. *Tests: mirror existing sqlite
  repo tests; crash/restart round-trip.*
- **Phase 4 — Open use case + rollback.** The leg-risk core. *Tests: happy path, leg-B
  failure -> rollback, idempotency.*
- **Phase 5 — Monitor + reconcile use cases.** Exit execution + startup/periodic
  reconciliation. *Tests: exit triggers, externally-closed leg, liquidation.*
- **Phase 6 — Wiring.** Scheduler `position_monitor` job + execution hook; `main.py`
  builds exchanges only when `EXECUTION_ENABLED`; startup reconciliation; Telegram
  commands + formatters; health surfaces open-position count.
- **Phase 7 — Rollout** through `EXECUTION_MODE`: paper -> testnet -> live small -> scale.

## 8. Open items / inputs needed

1. **Credentials** (in `.env`, never committed): per-venue testnet + live API
   key/secret with **futures-trade permission, withdrawals DISABLED, IP-whitelisted**;
   Hyperliquid needs a wallet address + a **dedicated** private key (ideally an
   API/agent wallet, not the main wallet).
2. **Risk numbers:** starting values for notional/leverage/caps/thresholds, or accept the
   `.env.example` defaults.
3. **Funding-edge semantics:** verify how Loris rate values map to per-interval funding
   (8h vs 1h) so net-edge math is correct — validated against ccxt live funding in
   Phase 2.
4. **Symbol/venue scope:** any symbol whitelist/blacklist and a hard min-liquidity bar
   (e.g., OI-rank ceiling) for eligible markets.

## 9. Riskiest decisions to sign off

- The **paper -> testnet -> live** gate and single-flag swap.
- The **leg-rollback** behavior (auto market-closing a filled leg when the hedge fails).
