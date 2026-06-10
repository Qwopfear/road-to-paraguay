# Loris Funding Monitor

Production-grade funding rate arbitrage monitor. Continuously polls [Loris Tools](https://loristools.com) for cross-exchange funding rate opportunities and delivers configurable alerts to Telegram.

On a separate, slower cadence it also sends a **reliability-scored top-10 digest** — the best funding spreads ranked by APY but discounted by how stably each spread has held up over the last ~7 days of historical funding data, so momentary spikes don't dominate.

---

## Architecture

`FundingScheduler` drives **two independent APScheduler jobs** on their own cadences:
the fast `funding_scan` cycle (alerts) and the slower `reliable_digest` cycle (top-10 digest).

```
┌──────────────────────────────────────────────────────────────────────┐
│                          FundingScheduler                            │
│  (APScheduler, asyncio — two jobs, separate intervals)               │
└──────────┬──────────────────────────────────────┬────────────────────┘
           │ funding_scan                          │ reliable_digest
           │ every CHECK_INTERVAL_SECONDS          │ every DIGEST_INTERVAL_SECONDS
           ▼                                       ▼
   (scan → alert pipeline, below)        SendReliableDigestUseCase
                                          1. read latest scan snapshot
                                          2. load 7d history per opp
                                             (SqliteHistoricalFundingRepository)
                                          3. ReliabilityScorer.score()
                                          4. filter ≥ MIN_RELIABILITY,
                                             sort by reliability-adjusted APY,
                                             take top 10 → Notifier

── funding_scan ────────────────────────────────────────────────────────
┌──────────────────────────────────────────────────────────────────────┐
│                      ScanFundingUseCase                              │
│                                                                      │
│  1. FundingProvider.fetch_opportunities()                            │
│         │                                                            │
│         ▼   (DTOs)                                                   │
│  2. OpportunityService.upsert()  ◄──► OpportunityRepository         │
│         │                                (InMemory / Postgres / Redis)│
│         ▼   (domain entities)                                        │
│  3. AlertEngine.evaluate_many()                                      │
│         │                                                            │
│         │  [SpreadThreshold] [APYThreshold] [NewOpportunity]        │
│         │  [PersistentOpportunity] [TopN] [ExchangeSpecific] [OI]   │
│         │  [OpportunityDisappeared]                                 │
│         ▼   (alerts)                                                 │
│  4. OpportunityService.remove_stale() → disappeared alerts          │
└─────────────────────┬────────────────────────────────────────────────┘
                      │  []Alert
                      ▼
┌──────────────────────────────────────────────────────────────────────┐
│                    NotifyAlertsUseCase                               │
│                                                                      │
│   Notifier (interface)                                               │
│   ├── TelegramNotifier      ← implemented                            │
│   ├── DiscordNotifier       ← plug in                                │
│   └── SlackNotifier         ← plug in                                │
└──────────────────────────────────────────────────────────────────────┘
                      │
                      ▼
             Telegram message sent
```

### Layer Map

| Layer | Package | Responsibility |
|---|---|---|
| Domain | `app.domain` | Entities (incl. `ScoredOpportunity`), value objects (`ReliabilityScore`), repository contracts, domain services (`ReliabilityScorer`) |
| Application | `app.application` | Use cases (incl. `SendReliableDigestUseCase`), alert strategies, alert engine, provider/notifier interfaces |
| Infrastructure | `app.infrastructure` | Loris API client, Telegram notifier, in-memory + SQLite historical repositories, settings |
| Scheduler | `app.scheduler` | APScheduler-backed periodic driver |
| Monitoring | `app.monitoring` | FastAPI health / readiness / metrics endpoints |

**Dependency rule:** inner layers never import from outer layers. Infrastructure depends on interfaces, not vice versa.

---

## Quick Start (local)

### Prerequisites

- Python 3.11+
- [Poetry](https://python-poetry.org/)

```bash
# 1. Clone and install
git clone <repo>
cd loris-funding-monitor
poetry install

# 2. Configure
cp .env.example .env
# Edit .env — at minimum set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID

# 3. Run
poetry run python -m app.main
```

### Docker

```bash
# Copy and fill .env
cp .env.example .env

# Build and start all services
docker compose up --build

# Logs
docker compose logs -f app
```

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | **required** | Bot token from [@BotFather](https://t.me/BotFather) |
| `TELEGRAM_CHAT_ID` | **required** | Target chat or group ID |
| `LORIS_API_BASE_URL` | `https://api.loris.tools` | Loris Tools API base URL |
| `LORIS_API_KEY` | `` | API key (if required) |
| `LORIS_API_TIMEOUT_SECONDS` | `10` | Per-request timeout |
| `LORIS_API_MAX_RETRIES` | `3` | Max retries with exponential backoff |
| `CHECK_INTERVAL_SECONDS` | `60` | Scan polling interval |
| `DIGEST_INTERVAL_SECONDS` | `3600` | Reliability digest cadence (independent of the scan loop) |
| `MIN_SPREAD_BPS` | `20` | Minimum spread to alert on (basis points) |
| `MIN_APY` | `100` | Minimum APY to alert on (%) |
| `TOP_N_OPPORTUNITIES` | `10` | Alert when symbol enters top-N by APY |
| `PERSISTENT_OPPORTUNITY_MIN_CHECKS` | `3` | Alert after N consecutive appearances |
| `MAX_ALERTS_PER_CYCLE` | `10` | Cap on alerts sent per scan (top-ranked by severity, then APY) |
| `WATCH_EXCHANGES` | `` | Comma-separated exchange filter (empty = all) |
| `WATCH_SYMBOLS` | `` | Comma-separated symbol filter (empty = all) |
| `MAX_OI_RANK` | `0` | OI rank filter (0 = disabled) |
| `RELIABILITY_WINDOW_HOURS` | `168` | Historical window scored for reliability (~7 days) |
| `MIN_RELIABILITY` | `0.5` | Min reliability score (0–1) to include an opp in the digest |
| `RELIABILITY_WEIGHT_POSITIVE_FRACTION` | `0.6` | Score weight: spread stayed in profitable direction |
| `RELIABILITY_WEIGHT_VOLATILITY` | `0.2` | Score weight: spread stability (lower volatility is better) |
| `RELIABILITY_WEIGHT_COMPLETENESS` | `0.2` | Score weight: data points present vs. expected |
| `HISTORICAL_DB_PATH` | `data/historical_funding.db` | SQLite DB of backfilled funding history |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `LOG_FORMAT` | `json` | `json` (production) or `console` (development) |
| `HEALTH_PORT` | `8082` | Port for health/readiness endpoints (8080/8081 reserved on the deploy host) |
| `APP_ENV` | `production` | `production` / `development` / `test` |
| `DRY_RUN` | `false` | Log alerts instead of sending to Telegram |

---

## Testing

```bash
# All tests with coverage
poetry run pytest

# Unit tests only
poetry run pytest tests/unit/

# Integration tests only
poetry run pytest tests/integration/

# With verbose output
poetry run pytest -v

# Coverage report
poetry run pytest --cov-report=html
open htmlcov/index.html
```

Target: **>90% coverage** (enforced in CI). Currently **163 tests, 93.7% coverage**.

---

## Example Telegram Message

```
⚠️ Funding Opportunity  📊

Symbol:  `BTC`
Spread:  `35.0 bps`
APY:     `382.0%`

Buy (Long):   `Hyperliquid`
Sell (Short): `Binance`

Trigger: Spread 35.0 bps exceeds threshold 20 bps
Detected: `2026-06-02 12:01 UTC`

_threshold_bps: 20.0_
```

---

## Reliability-Scored Digest

A second, slower job ranks the **top 10 funding spreads by reliability-adjusted APY**
(`APY × reliability_score`), so spreads that held up over the historical window outrank
one-off spikes. Each opportunity is scored from a 7-day funding history on a blend of:

- **positive_fraction** — share of timestamps the spread stayed in its profitable direction (persistence)
- **volatility** — normalized std-dev of the spread (lower = more stable)
- **data_completeness** — points present vs. expected over the window

Opportunities below `MIN_RELIABILITY` are dropped before the top-10 cut.

### Historical backfill

The digest reads `data/historical_funding.db`, populated by a one-time backfill of hourly
funding rates for every symbol across all exchanges:

```bash
# Resumable — already-fetched symbols are skipped; re-run to fill gaps.
# Use low concurrency to avoid HTTP 429 rate limiting.
poetry run python scripts/fetch_historical.py --concurrency 1

# Verify coverage
python3 -c "import sqlite3;c=sqlite3.connect('data/historical_funding.db');\
print(c.execute('SELECT status,COUNT(*) FROM fetch_log GROUP BY status').fetchall());\
print(c.execute('SELECT COUNT(*),COUNT(DISTINCT symbol) FROM funding_history').fetchall())"
```

> **Note — window staleness:** the DB is a point-in-time snapshot. The scored window slides
> forward in real time, so after ~7 days the backfilled data falls out of range and scores
> decay toward zero. Re-run the backfill (e.g. on a nightly schedule) to keep it fresh.

### Example digest message

```
📊 Reliable Funding Digest — 2026-06-03 22:06 UTC
Top 10 by reliability-adjusted APY

# 1  LAB      bybit → phemex      APY  894.5%  rel 0.64  168pts 100%
# 2  WAL      bluefin → cryptocom APY   85.1%  rel 0.71  168pts 100%
...
```

`168pts 100%` = sample size / data completeness over the window.

---

## Adding a New Alert Strategy

1. Create `src/app/application/use_cases/strategies/my_strategy.py`:

```python
from app.application.interfaces.alert_strategy import AlertStrategy
from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.repositories.opportunity_repository import OpportunityRepository

class MyCustomStrategy(AlertStrategy):
    def __init__(self, threshold: float, enabled: bool = True) -> None:
        self._threshold = threshold
        self._enabled = enabled

    @property
    def name(self) -> str:
        return "my_custom_strategy"

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    async def evaluate(
        self,
        opportunity: FundingOpportunity,
        repository: OpportunityRepository,
    ) -> Alert | None:
        if opportunity.some_field < self._threshold:
            return None
        return Alert(
            alert_type=AlertType.SPREAD_THRESHOLD,  # or add a new type
            severity=AlertSeverity.WARNING,
            ...
        )
```

2. Export it from `strategies/__init__.py`.

3. Wire it in `main.py` `build_strategies()`.

No other changes needed. The `AlertEngine` picks it up automatically.

---

## Adding a New Notification Provider

1. Create `src/app/infrastructure/notifications/discord.py`:

```python
from app.application.interfaces.notifier import Notifier
from app.domain.entities.alert import Alert

class DiscordNotifier(Notifier):
    async def send(self, alert: Alert) -> None: ...
    async def send_batch(self, alerts: list[Alert]) -> None: ...
    async def health_check(self) -> bool: ...
```

2. In `main.py`, add it to the `NotifyAlertsUseCase` notifiers list.

Zero changes to business logic.

---

## Adding a Persistent Repository

1. Create `src/app/infrastructure/repositories/postgres_repository.py` implementing `OpportunityRepository`.

2. Swap `InMemoryOpportunityRepository` for it in `main.py`.

The application layer never changes.

---

## Observability

| Endpoint | Description |
|---|---|
| `GET /health` | Liveness — returns `200 ok` if process is alive |
| `GET /ready` | Readiness — checks scheduler, Loris API, and notifiers |
| `GET /metrics` | Placeholder for future Prometheus integration |

JSON logs are emitted to stdout in production:

```json
{
  "event": "funding_scan_completed",
  "timestamp": "2026-06-02T12:01:05.123Z",
  "opportunities_found": 14,
  "disappeared": 2,
  "alerts_generated": 7,
  "duration_ms": 125
}
```

---

## Automated Execution (delta-neutral funding capture)

Beyond alerting, the bot can **automatically open and manage delta-neutral
positions**: long the cheap-funding venue, short the expensive one, equal
notional, hold to collect funding, auto-close on funding compression/flip or
stop-loss. Full design: [docs/automated-execution-plan.md](docs/automated-execution-plan.md).

```env
EXECUTION_ENABLED=true          # kill switch, default false
EXECUTION_MODE=paper            # paper | testnet | live — going live is this one flip
TRADEABLE_EXCHANGES=binance,bybit,okx,hyperliquid
```

- **paper** — simulated fills over real public market data; no credentials needed.
- **testnet** — real orders on each venue's sandbox using the `*_TESTNET_*` env slot.
- **live** — production orders using the live credential slot (trade-only keys,
  withdrawals disabled, IP-whitelisted).

Safety model: position intent is persisted to SQLite **before** any order is
sent; a failed second leg triggers an automatic market-close of the first
(`ROLLED_BACK`); startup reconciliation repairs state against real venue
positions after a crash; risk caps (`MAX_CONCURRENT_POSITIONS`,
`MAX_TOTAL_NOTIONAL_USD`, `PER_VENUE_MAX_NOTIONAL_USD`) bound exposure.

Telegram commands when execution is enabled:

| Command | Effect |
|---|---|
| `/positions` | List active positions |
| `/close <id-prefix>` | Market-close one position |
| `/pnl` | Realized PnL summary |
| `/halt` | Stop new entries immediately (exits keep running) |
| `/resume` | Re-enable entries |

## Future Improvements

- **Postgres / Redis repository** — persistence across restarts
- **Prometheus metrics** — opportunity counts, alert rates, API latency histograms
- **Web dashboard** — FastAPI + HTMX opportunity table
- **Discord / Slack / Email notifiers** — implement `Notifier` interface
- **Alert deduplication** — suppress repeated alerts within a cooldown window
- **Symbol filter** — `WATCH_SYMBOLS` env var integration in strategies
- **Live history refresh** — keep the reliability window fresh via a scheduled re-fetch or by streaming live scan points into `funding_history` (currently a one-time backfill that goes stale after ~7 days)
- **Back-testing** — replay historical funding data against strategy configurations
- **Multiple Loris accounts / API keys** — fan-out provider pattern
