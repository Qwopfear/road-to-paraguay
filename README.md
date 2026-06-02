# Loris Funding Monitor

Production-grade funding rate arbitrage monitor. Continuously polls [Loris Tools](https://loristools.com) for cross-exchange funding rate opportunities and delivers configurable alerts to Telegram.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                          FundingScheduler                            │
│  (APScheduler, asyncio, configurable interval)                       │
└─────────────────────┬────────────────────────────────────────────────┘
                      │  every N seconds
                      ▼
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
| Domain | `app.domain` | Entities, value objects, repository contracts, domain services |
| Application | `app.application` | Use cases, alert strategies, alert engine, provider/notifier interfaces |
| Infrastructure | `app.infrastructure` | Loris API client, Telegram notifier, in-memory repository, settings |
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
| `LORIS_API_BASE_URL` | `https://api.loristools.com` | Loris Tools API base URL |
| `LORIS_API_KEY` | `` | API key (if required) |
| `LORIS_API_TIMEOUT_SECONDS` | `10` | Per-request timeout |
| `LORIS_API_MAX_RETRIES` | `3` | Max retries with exponential backoff |
| `CHECK_INTERVAL_SECONDS` | `60` | Polling interval |
| `MIN_SPREAD_BPS` | `20` | Minimum spread to alert on (basis points) |
| `MIN_APY` | `100` | Minimum APY to alert on (%) |
| `TOP_N_OPPORTUNITIES` | `10` | Alert when symbol enters top-N by APY |
| `PERSISTENT_OPPORTUNITY_MIN_CHECKS` | `3` | Alert after N consecutive appearances |
| `WATCH_EXCHANGES` | `` | Comma-separated exchange filter (empty = all) |
| `WATCH_SYMBOLS` | `` | Comma-separated symbol filter (empty = all) |
| `MAX_OI_RANK` | `0` | OI rank filter (0 = disabled) |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `LOG_FORMAT` | `json` | `json` (production) or `console` (development) |
| `HEALTH_PORT` | `8080` | Port for health/readiness endpoints |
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

Target: **>90% coverage** (enforced in CI).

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

## Future Improvements

- **Postgres / Redis repository** — persistence across restarts
- **Prometheus metrics** — opportunity counts, alert rates, API latency histograms
- **Web dashboard** — FastAPI + HTMX opportunity table
- **Discord / Slack / Email notifiers** — implement `Notifier` interface
- **Alert deduplication** — suppress repeated alerts within a cooldown window
- **Symbol filter** — `WATCH_SYMBOLS` env var integration in strategies
- **Back-testing** — replay historical funding data against strategy configurations
- **Multiple Loris accounts / API keys** — fan-out provider pattern
