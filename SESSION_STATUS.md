# Session Status — Reliability-Scored Top-10 Funding Digest

_Last updated: 2026-06-04_

## Summary

Implemented and ran the reliability-scored digest feature end-to-end, completed the
historical backfill, added a per-cycle alert cap, fixed a Telegram formatting bug, and
launched the stack via Docker Compose. Core functionality is verified; two operational
issues remain open (see below).

## Plan progress (`plan.txt`) — all 8 steps DONE

| Step | Status |
|------|--------|
| 1 — Historical backfill | ✅ 1,236 symbols fetched, 1,070,805 rows, **1 error** (`ICNT`, no API data) |
| 2 — HistoricalFundingRepository port + SQLite adapter | ✅ |
| 3 — ReliabilityScorer + ReliabilityScore VO | ✅ |
| 4 — SendReliableDigestUseCase | ✅ |
| 5 — format_reliable_digest | ✅ |
| 6 — Scheduler dual jobs (scan + digest) | ✅ |
| 7 — Settings + main.py wiring | ✅ |
| 8 — Tests | ✅ **170 passing, 94.12% coverage** |

## Changes made this session

- **Port 8082 everywhere** (8080/8081 reserved on host): `settings.py` default, `.env`,
  `.env.example`, `Dockerfile` (EXPOSE + HEALTHCHECK), `docker-compose.yml` (`8082:8082` +
  healthcheck).
- **Per-cycle alert cap** — new `MAX_ALERTS_PER_CYCLE=10` setting; `NotifyAlertsUseCase`
  now ranks alerts by severity then APY and sends only the top N. Prevents flooding
  Telegram (scans generate ~1,500–2,200 alerts/cycle). Added `tests/unit/test_notify_alerts.py`.
- **Fixed MarkdownV2 escaping bug** — `format_telegram_message` left reserved chars
  (`.`, `(`, `)`, `!`, …) unescaped in the trigger text + metadata, so Telegram rejected
  **every** alert (`character '.' is reserved`). Added `_escape_mdv2()` + regression tests.
- **Docker data mount** — bind-mounted `./data:/app/data` so the container can read the
  239 MB `historical_funding.db` (Dockerfile only copies `src/`). App opens it `mode=ro`.
- **Docs** — `README.md` updated (digest section, backfill commands, env vars, port,
  test count, architecture diagram); project memory updated.

## Docker run results

- ✅ Stack built and started; all 3 containers healthy (app on 8082, postgres, redis).
- ✅ Startup Telegram message delivered (plain text, parse_mode=None).
- ✅ **Alert cap verified live**: `alerts_capped total=1602 sent=10 max_alerts=10`.
- ✅ **Escaping fix verified live**: error changed from `character '.' is reserved` →
  `Timed out` (formatting no longer the problem).

## OPEN ISSUES — pick up here

1. **Telegram network timeout** — capped alert batch failed with `telegram_send_failed:
   "Timed out"` reaching the Bot API. Startup message succeeded, so connectivity is at
   least intermittent. Needs investigation: container egress to `api.telegram.org`,
   timeout/retry tuning in `TelegramNotifier`, or the 0.05s batch spacing.
2. **Stack exited unexpectedly** — app logged `shutdown_signal_received` and all three
   containers `Exited (0)` simultaneously (cause unknown — no `down`/`stop` was issued).
   Re-run `docker compose up -d` and confirm it stays up. **Stack was NOT running at end
   of session** (a restart command was declined).
3. **Digest not yet observed live** — `DIGEST_INTERVAL_SECONDS=3600`, so no reliability
   digest fired during the run. Mounted DB read-only confirmed reachable in config but
   not yet exercised by the digest job. To verify sooner, temporarily set a short interval.

## Known follow-up (out of scope, documented)

- **History staleness**: `historical_funding.db` is a one-time snapshot; the 7-day scored
  window slides forward, so scores decay to zero after ~7 days. Needs a scheduled re-fetch
  or live `append()` from scans.

## Useful commands

```bash
# Restart stack
docker compose up -d

# App logs (follow)
docker compose logs -f app

# Tests
poetry run pytest -q

# Verify backfill coverage
python3 -c "import sqlite3;c=sqlite3.connect('data/historical_funding.db');\
print(c.execute('SELECT status,COUNT(*) FROM fetch_log GROUP BY status').fetchall());\
print(c.execute('SELECT COUNT(*),COUNT(DISTINCT symbol) FROM funding_history').fetchall())"
```
