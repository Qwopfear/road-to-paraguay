from __future__ import annotations

from datetime import datetime

from app.domain.entities.alert import Alert, AlertSeverity, AlertType
from app.domain.entities.funding_opportunity import FundingOpportunity
from app.domain.entities.scored_opportunity import ScoredOpportunity

_SEVERITY_EMOJI = {
    AlertSeverity.INFO: "ℹ️",
    AlertSeverity.WARNING: "⚠️",
    AlertSeverity.CRITICAL: "🚨",
}

_TYPE_EMOJI = {
    AlertType.SPREAD_THRESHOLD: "📊",
    AlertType.APY_THRESHOLD: "📈",
    AlertType.NEW_OPPORTUNITY: "🆕",
    AlertType.OPPORTUNITY_DISAPPEARED: "❌",
    AlertType.PERSISTENT_OPPORTUNITY: "🔁",
    AlertType.TOP_N_OPPORTUNITY: "🏆",
    AlertType.EXCHANGE_SPECIFIC: "🔍",
    AlertType.OI_RANK_FILTER: "💰",
}

# Characters Telegram MarkdownV2 reserves; any literal use in dynamic text must
# be backslash-escaped or the API rejects the whole message.
_MDV2_SPECIAL = set(r"_*[]()~`>#+-=|{}.!")


def _escape_mdv2(text: str) -> str:
    """Escape MarkdownV2 reserved characters in free-form dynamic text."""
    return "".join(f"\\{ch}" if ch in _MDV2_SPECIAL else ch for ch in str(text))


def format_telegram_message(alert: Alert) -> str:
    """Produce a clean, readable Telegram MarkdownV2-safe message."""
    severity_emoji = _SEVERITY_EMOJI.get(alert.severity, "•")
    type_emoji = _TYPE_EMOJI.get(alert.alert_type, "•")

    header = f"{severity_emoji} *Funding Opportunity*  {type_emoji}"

    lines = [
        header,
        "",
        f"*Symbol:* `{alert.symbol}`",
        f"*Spread:* `{alert.spread_bps:.1f} bps`",
        f"*APY:* `{alert.apy:.1f}%`",
        "",
        f"*Buy \\(Long\\):*  `{alert.long_exchange.capitalize()}`",
        f"*Sell \\(Short\\):* `{alert.short_exchange.capitalize()}`",
        "",
        f"*Trigger:* {_escape_mdv2(alert.message)}",
        f"*Detected:* `{alert.triggered_at.strftime('%Y-%m-%d %H:%M UTC')}`",
    ]

    if alert.metadata:
        extra = "  ".join(
            f"{_escape_mdv2(k)}: {_escape_mdv2(v)}" for k, v in alert.metadata.items()
        )
        lines.extend(["", f"_{extra}_"])

    return "\n".join(lines)


def format_startup_message(env: str, interval: int, dry_run: bool) -> str:
    mode = " [DRY RUN]" if dry_run else ""
    return (
        f"🚀 Loris Monitor started{mode}\n"
        f"Env: {env} | Interval: {interval}s\n"
        f"Health: OK"
    )


def format_funding_digest(opportunities: list[FundingOpportunity]) -> str:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    if not opportunities:
        return f"📊 Funding Rates — {now}\nNo opportunities tracked yet."

    sorted_opps = sorted(opportunities, key=lambda o: o.apy, reverse=True)
    lines = [f"📊 Funding Rates — {now}", f"{len(sorted_opps)} opportunities\n"]

    for i, opp in enumerate(sorted_opps, 1):
        lines.append(
            f"#{i:>2}  {opp.symbol:<8} "
            f"{opp.long_exchange} → {opp.short_exchange:<10} "
            f"{opp.spread_bps:>7.1f} bps   APY {opp.apy:>7.1f}%"
        )

    return "\n".join(lines)


def format_reliable_digest(scored: list[ScoredOpportunity]) -> str:
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    if not scored:
        return f"📊 Reliable Funding Digest — {now}\nNo qualifying opportunities."

    top = scored[:10]
    lines = [
        f"📊 Reliable Funding Digest — {now}",
        f"Top {len(top)} by reliability-adjusted APY\n",
    ]

    for i, s in enumerate(top, 1):
        opp = s.opportunity
        rel = s.reliability
        completeness_pct = int(float(rel.data_completeness) * 100)
        lines.append(
            f"#{i:>2}  {opp.symbol:<8} "
            f"{opp.long_exchange} → {opp.short_exchange:<10} "
            f"APY {float(opp.apy):>7.1f}%  "
            f"rel {float(rel.score):.2f}  "
            f"{rel.sample_size}pts {completeness_pct}%"
        )

    return "\n".join(lines)
