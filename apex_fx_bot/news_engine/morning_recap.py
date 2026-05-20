"""
Morning macro recap generator. Produces a human-readable summary of:
  - upcoming high-impact events
  - expected volatility (based on # / spacing of events)
  - strong vs weak currencies (heuristic from recent multi-pair price action)
  - pairs to avoid
  - session outlook
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List

from apex_fx_bot.config.settings import settings
from apex_fx_bot.database import repository as repo
from apex_fx_bot.news_engine.filter import SYMBOL_CURRENCIES, symbol_affected_by
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


async def build_morning_recap(price_changes_24h: Dict[str, float] | None = None) -> str:
    price_changes_24h = price_changes_24h or {}
    today_events = await repo.todays_news()
    high = [e for e in today_events if e.impact == "HIGH"]
    medium = [e for e in today_events if e.impact == "MEDIUM"]

    # Strong/weak currencies via 24h change
    ccy_score: Dict[str, float] = defaultdict(float)
    ccy_count: Dict[str, int] = defaultdict(int)
    for sym, chg in price_changes_24h.items():
        ccys = SYMBOL_CURRENCIES.get(sym)
        if not ccys or len(ccys) < 2:
            continue
        base, quote = ccys[0], ccys[1]
        ccy_score[base] += chg
        ccy_score[quote] -= chg
        ccy_count[base] += 1
        ccy_count[quote] += 1
    averaged = {c: ccy_score[c] / max(1, ccy_count[c]) for c in ccy_score}
    ranked = sorted(averaged.items(), key=lambda x: x[1], reverse=True)
    strongest = ranked[:3]
    weakest = ranked[-3:][::-1]

    # Pairs to avoid: any symbol with at least one HIGH event today
    avoid: List[str] = []
    for sym in SYMBOL_CURRENCIES:
        if any(symbol_affected_by(e, sym) for e in high):
            avoid.append(sym)

    # Build text
    now = datetime.now(timezone.utc)
    lines = []
    lines.append(f"<b>🌅 Apex FX – Daily Macro Brief</b>")
    lines.append(f"<i>{now.strftime('%A, %d %B %Y — %H:%M UTC')}</i>")
    lines.append("")
    lines.append(f"<b>High Impact Events Today:</b> {len(high)}")
    for e in high[:8]:
        lines.append(f"  • {e.ts.strftime('%H:%M')} | {e.currency} | {e.event}")
    if not high:
        lines.append("  • None scheduled")

    lines.append("")
    lines.append(f"<b>Medium Impact:</b> {len(medium)}")
    lines.append("")
    if strongest:
        lines.append("<b>Strongest currencies (24h):</b> " +
                     ", ".join(f"{c} ({v*100:+.2f}%)" for c, v in strongest))
    if weakest:
        lines.append("<b>Weakest currencies (24h):</b> " +
                     ", ".join(f"{c} ({v*100:+.2f}%)" for c, v in weakest))
    lines.append("")
    lines.append(f"<b>Pairs to AVOID today:</b> "
                 + (", ".join(avoid) if avoid else "None"))
    lines.append("")

    # Volatility outlook
    vol = "ELEVATED" if len(high) >= 3 else "NORMAL" if len(high) >= 1 else "LOW"
    lines.append(f"<b>Expected volatility:</b> {vol}")

    # Session outlook
    lines.append("")
    lines.append("<b>Session outlook:</b>")
    lines.append("  • London (07-12 UTC): Best for EUR/GBP pairs")
    lines.append("  • LDN/NY Overlap (12-16 UTC): Highest liquidity & range")
    lines.append("  • New York (16-21 UTC): USD pairs + indices")
    lines.append("")
    lines.append("<i>Trade only A+ setups. Patience > frequency.</i>")
    return "\n".join(lines)
