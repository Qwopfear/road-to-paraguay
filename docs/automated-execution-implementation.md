# Automated Delta-Neutral Execution — Implementation Reference

Implemented: **2026-06-10** · Design doc: [automated-execution-plan.md](automated-execution-plan.md)
Verification: **355 tests passing, 94.7% coverage** (172 new tests) · ruff/mypy clean on all new files

This document is the complete handoff reference for the execution layer: what exists,
where it lives, how it behaves, how to configure it, and how to roll it out.

---

## 1. What it does

When the existing scan pipeline finds a qualified funding opportunity, the system
automatically opens **two offsetting perpetual positions** — long on the cheap-funding
venue, short on the expensive one, equal notional (delta-neutral) — holds them to
collect funding, and auto-closes when the funding edge compresses/flips or the legs
breach a stop-loss. The read-only scan → alert → digest pipeline is unchanged.

Everything is gated behind `EXECUTION_ENABLED=false` by default. **No orders can ever
be placed until that flag is flipped.**

## 2. File inventory

### Domain (pure — no I/O, fully unit-testable)

| File | Contents |
|---|---|
| `src/app/domain/value_objects/position_status.py` | `PositionStatus` enum + transition table (`OPENING→OPEN/FAILED/ROLLED_BACK`, `OPEN→CLOSING/CLOSED`, `CLOSING→CLOSED/OPEN`); `is_terminal`, `is_active`, `can_transition_to` |
| `src/app/domain/value_objects/market.py` | `MarketInfo` (price, min-notional, min-amount, amount step, max leverage), `FundingInfo` (rate, interval, `rate_bps_per_day` normalization), `ExchangePosition` (live venue position) |
| `src/app/domain/entities/order.py` | `OrderSide`, `OrderRequest`, `OrderFill` (frozen pydantic) |
| `src/app/domain/entities/position.py` | `NeutralPosition` — immutable; transition helpers (`opened`, `closing`, `closed`, `reopened`, `failed`, `rolled_back`) enforce the state machine and raise on illegal transitions |
| `src/app/domain/services/position_sizer.py` | `PositionSizer.size()` → equal base amount honoring capital × leverage, per-venue/total cap headroom, the coarser amount step, both venues' min-notional/min-amount. Returns `SizingDecision(ok, amount, notional_usd, reason)` |
| `src/app/domain/services/exit_policy.py` | `ExitPolicy.evaluate()` → close on net funding (bps/day, interval-normalized) ≤ floor, or combined unrealized PnL ≤ −stop-loss-bps of notional. Stop-loss checked first |
| `src/app/domain/services/execution_policy.py` | `ExecutionPolicy.qualify()` → allowlist, APY floor, OI-rank liquidity bar, symbol dedupe, concurrent cap, total-notional cap. Also `deployed_notional()` helper |
| `src/app/domain/services/venue_priority.py` | `LESS_LIQUID_FIRST = (hyperliquid, okx, bybit, binance)`; open hard leg first, close in reverse |
| `src/app/domain/services/pnl.py` | `leg_pnl(entry, close)` — price PnL net of fees (funding accrues to balance, not visible via fills) |
| `src/app/domain/repositories/position_repository.py` | `PositionRepository` port: `save` (upsert), `get`, `get_by_status`, `get_active`, `get_all` |

### Application

| File | Contents |
|---|---|
| `src/app/application/interfaces/trading_exchange.py` | `TradingExchange` port (`market_info`, `funding_info`, `balance_usd`, `place_market_order`, `position`, `close_position`, `close`) + `TradingExchangeError`. Use cases never import ccxt |
| `src/app/application/services/execution_state.py` | `ExecutionState` — runtime `/halt`–`/resume` switch; blocks new entries only, exits keep running |
| `src/app/application/use_cases/open_position.py` | `OpenPositionUseCase` — entry flow + rollback (see §3) |
| `src/app/application/use_cases/manage_positions.py` | `ManagePositionsUseCase` — exit monitoring, manual `/close`, external-change handling |
| `src/app/application/use_cases/reconcile_positions.py` | `ReconcilePositionsUseCase` — startup/periodic DB-vs-venue repair |

### Infrastructure

| File | Contents |
|---|---|
| `src/app/infrastructure/trading/symbol_mapper.py` | `to_ccxt_symbol("BTC","binance") → "BTC/USDT:USDT"`; hyperliquid settles in USDC |
| `src/app/infrastructure/trading/ccxt_exchange.py` | `CcxtExchange` adapter over `ccxt.async_support`; parses precision (int = decimal places, float = tick size), funding interval (`"8h"` → 8, default 8), re-fetches stub order responses, sums USDT/USDC/USD collateral, wraps all errors in `TradingExchangeError` |
| `src/app/infrastructure/trading/paper_exchange.py` | `PaperExchange` — simulated instant fills at current price + `fee_bps`; tracks positions/balance/realized PnL in memory; proxies market data to an optional credential-less real data source |
| `src/app/infrastructure/trading/exchange_factory.py` | `ExchangeFactory.build()` → one exchange per allowlisted venue. paper = PaperExchange over public ccxt data; testnet = `*_TESTNET_*` creds + `set_sandbox_mode(True)`; live = live creds. Binance maps to ccxt `binanceusdm`. Missing creds raise at startup with the exact missing field names |
| `src/app/infrastructure/repositories/sqlite_position_repository.py` | Full-entity JSON snapshots (Decimals round-trip exactly as strings) + denormalized status/symbol columns; WAL; `asyncio.to_thread`; corrupt rows skipped with error log |
| `src/app/infrastructure/notifications/formatters.py` | Added: opened / failed / rolled-back / rollback-failure / closed / reconcile-mismatch / positions-summary / pnl-summary / execution-status messages (HTML) |
| `src/app/infrastructure/notifications/telegram_commands.py` | `/positions`, `/close <id-prefix>`, `/pnl`, `/halt`, `/resume` — registered only when execution is wired |
| `src/app/scheduler/funding_scheduler.py` | Entry hook after each scan (ranked snapshot → `OpenPositionUseCase`, skipped when halted) + `position_monitor` job every `POSITION_MONITOR_INTERVAL_SECONDS` |
| `src/app/monitoring/health.py` | `/health` now includes `open_positions` count when execution is enabled |
| `src/app/main.py` | Builds the whole execution stack only when `EXECUTION_ENABLED=true`; **runs reconciliation before the scheduler starts**; closes exchange clients on shutdown |

### Tests

| File | Covers |
|---|---|
| `tests/unit/test_position_entities.py` | Entity validation, status transitions, funding normalization |
| `tests/unit/test_position_sizer.py` / `test_exit_policy.py` / `test_execution_policy.py` | All pure-policy edge cases (sub-min-notional, step rounding, cap exhaustion, funding flip, stop-loss, dedupe…) |
| `tests/unit/test_symbol_mapper.py` / `test_ccxt_exchange.py` / `test_paper_exchange.py` / `test_exchange_factory.py` | Adapter parsing, fill/fee handling, mode/credential selection |
| `tests/integration/test_sqlite_position_repository.py` | Round-trip, upsert, ordering, **crash/restart recovery**, corrupt rows |
| `tests/unit/test_open_position.py` | Happy path, leg ordering, **leg-B failure → rollback**, rollback-close failure → stays active + critical alert, all entry guards |
| `tests/unit/test_manage_positions.py` | Exit triggers, reverse close order, realized PnL, partial-close failure, externally-closed/liquidated legs, manual close |
| `tests/unit/test_reconcile_positions.py` | Every crash state × every venue state combination |
| `tests/unit/test_execution_commands.py` / `test_execution_formatters.py` / `test_execution_settings.py` / `test_scheduler_execution_hooks.py` | Wiring layer |
| `tests/fixtures/trading.py` | **Reusable fakes**: `FakeTradingExchange`, `InMemoryPositionRepository`, `RecordingNotifier` — use these for future execution work |

## 3. Safety model (how money is protected)

1. **Intent-before-orders.** The `OPENING` record is persisted to SQLite *before* any
   order is sent. A crash at any point can never produce untracked exposure.
2. **Leg ordering.** The less-liquid venue's leg goes first; the liquid venue completes
   the hedge. Closes run in reverse (liquid first).
3. **Rollback.** Leg A fails → `FAILED` (zero exposure, alert). Leg B fails → leg A is
   immediately market-closed → `ROLLED_BACK` with the rollback cost recorded. If the
   rollback close *itself* fails → position stays `OPENING` (active), a
   "ROLLBACK FAILED — NAKED EXPOSURE" alert demands manual action, and reconciliation
   keeps retrying.
4. **Live re-validation.** Loris numbers are never trusted for the trade decision —
   funding and prices are re-fetched from both venues via the port, and entry requires
   the live net edge ≥ `EXIT_MIN_FUNDING_BPS`.
5. **Startup reconciliation** runs before anything can trade. Recovery matrix:

   | DB says | Venues show | Action |
   |---|---|---|
   | OPENING | nothing | mark `FAILED` |
   | OPENING | both legs | reconstruct fills from venue data, mark `OPEN`, alert |
   | OPENING | one leg | close it, mark `ROLLED_BACK`, alert |
   | OPEN | both legs | no-op |
   | OPEN | nothing | mark `CLOSED` (`closed_externally`), alert |
   | OPEN | one leg | close survivor, mark `CLOSED`, alert |
   | CLOSING | nothing | mark `CLOSED` |
   | CLOSING | both legs | revert to `OPEN` (monitor re-evaluates) |
   | CLOSING | one leg | close survivor, mark `CLOSED` |

   The monitor loop applies the same one-leg/both-legs-gone handling between cycles
   (liquidation or manual close on the venue is detected within one monitor interval).
6. **Caps & switches.** `EXECUTION_ENABLED` (build-time gate, default off),
   `/halt` `/resume` (runtime gate, entries only), `MAX_CONCURRENT_POSITIONS`,
   `MAX_TOTAL_NOTIONAL_USD` (counts both legs), `PER_VENUE_MAX_NOTIONAL_USD`.

## 4. Configuration reference (all in `.env`, see `.env.example`)

| Variable | Default | Meaning |
|---|---|---|
| `EXECUTION_ENABLED` | `false` | Master gate; execution stack isn't even built when false |
| `EXECUTION_MODE` | `paper` | `paper` \| `testnet` \| `live` — selects credential slot + sandbox mode; going live is this one flip |
| `TRADEABLE_EXCHANGES` | empty | Venue allowlist (CSV). Supported: binance, bybit, okx, hyperliquid. Both legs must be listed |
| `EXECUTION_MIN_APY` | `150` | Entry APY floor (stricter than alert `MIN_APY`) |
| `CAPITAL_PER_POSITION_USD` | `200` | Capital per position; notional/leg = this × leverage |
| `LEVERAGE` | `2` | Capped by each venue's max leverage |
| `MAX_CONCURRENT_POSITIONS` | `3` | |
| `MAX_TOTAL_NOTIONAL_USD` | `1000` | Across both legs of all active positions |
| `PER_VENUE_MAX_NOTIONAL_USD` | `500` | Tighter bound for thin venues |
| `MAX_SLIPPAGE_BPS` | `10` | Reserved (see §6 — order-book depth check not yet implemented) |
| `EXIT_MIN_FUNDING_BPS` | `5` | Close when live net edge (bps/day) ≤ this; also the entry re-validation floor |
| `STOP_LOSS_BPS` | `50` | Close when combined unrealized PnL ≤ −this × notional |
| `POSITION_MONITOR_INTERVAL_SECONDS` | `120` | Monitor job cadence |
| `POSITION_DB_PATH` | `data/positions.db` | |
| Credentials | empty | Testnet slot: `BINANCE_TESTNET_API_KEY/SECRET`, `BYBIT_TESTNET_*`, `OKX_TESTNET_*` (+`_PASSWORD`), `HYPERLIQUID_TESTNET_WALLET_ADDRESS/PRIVATE_KEY`. Live slot: same names without `TESTNET`. Keys must be trade-only, withdrawals disabled, IP-whitelisted; Hyperliquid should use a dedicated agent wallet |

## 5. Runbook

**Rollout (Phase 7):**
1. `EXECUTION_ENABLED=true`, `EXECUTION_MODE=paper`, set `TRADEABLE_EXCHANGES`.
   No credentials needed — paper mode uses real public prices/funding with simulated
   fills. Watch the Telegram open/close messages and `/pnl` for a few days.
2. Create testnet keys, fill the `*_TESTNET_*` slot, flip `EXECUTION_MODE=testnet`.
   Validates real order plumbing, fills parsing, and rollback against sandboxes.
3. Fill the live slot, flip `EXECUTION_MODE=live`. Keep default caps for the first
   trades, then scale.

**Operations:**
- `/positions` — active book · `/close <id-prefix>` — manual close (prefix from the
  open message, must match exactly one) · `/pnl` — realized history · `/halt` /
  `/resume` — entry gate · `GET /health` — includes `open_positions`
- Critical alerts to watch for: "ROLLBACK FAILED — NAKED EXPOSURE" and
  "PARTIAL CLOSE" — both mean directional exposure; the system retries each cycle,
  but intervene manually if they repeat.
- Logs (structlog JSON): `position_opened`, `position_closed`,
  `leg_b_failed_rolling_back`, `rollback_close_failed_naked_exposure`,
  `close_partial_naked_exposure`, `reconciliation_start`, `entry_hook_skipped`.

## 6. Known limitations / open items

- **Slippage check** (`MAX_SLIPPAGE_BPS`) is configured but not enforced — entry
  re-validation uses funding + last price, not order-book depth. Add a
  `fetch_order_book` check in `CcxtExchange`/`OpenPositionUseCase` to enforce it.
- **Realized PnL is price PnL net of trading fees only.** Funding payments accrue to
  the account balance and aren't attributed per-position (`fetch_funding_history`
  would be needed for exact attribution).
- **Funding-interval semantics** are normalized via ccxt's `interval` field (default
  8h when absent) and verified in unit tests, but should be sanity-checked against
  real venue data during the testnet phase (plan §8.3).
- **`closed_externally` positions record PnL 0** (unknown) — reconcile alerts say so.
- **Venue liquidity ordering** is the static `LESS_LIQUID_FIRST` tuple, not live depth.
- Repo has pre-existing ruff/mypy debt in old files (e.g. mypy "cannot subclass Any"
  on all ABC adapters, S104 in health.py); all new files are clean — keep it that way.
