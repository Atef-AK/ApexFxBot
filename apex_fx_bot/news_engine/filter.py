"""
News-aware signal filter.

Blocks new signals around high-impact events for affected symbols.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from dataclasses import dataclass
from typing import List, Optional, Set

from apex_fx_bot.config.settings import settings
from apex_fx_bot.database import repository as repo
from apex_fx_bot.database.models import NewsEvent
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


# Map symbols to the currencies whose news affects them.
SYMBOL_CURRENCIES = {
    "EURUSD": ("EUR", "USD"),
    "GBPUSD": ("GBP", "USD"),
    "USDJPY": ("USD", "JPY"),
    "GBPJPY": ("GBP", "JPY"),
    "EURJPY": ("EUR", "JPY"),
    "AUDUSD": ("AUD", "USD"),
    "NZDUSD": ("NZD", "USD"),
    "USDCAD": ("USD", "CAD"),
    "USDCHF": ("USD", "CHF"),
    "XAUUSD": ("USD",),
    "US30": ("USD",),
    "NAS100": ("USD",),
    "SPX500": ("USD",),
}


@dataclass
class NewsBlock:
    blocked: bool
    reason: str = ""
    event: Optional[NewsEvent] = None


def symbol_affected_by(event: NewsEvent, symbol: str) -> bool:
    ccys = SYMBOL_CURRENCIES.get(symbol, ())
    e_ccy = (event.currency or "").upper()
    e_country = (event.country or "").upper()
    # Country codes Finnhub uses (US, EU, GB, JP, etc.)
    country_to_ccy = {
        "US": "USD", "EU": "EUR", "GB": "GBP", "JP": "JPY",
        "AU": "AUD", "NZ": "NZD", "CA": "CAD", "CH": "CHF",
    }
    if e_ccy in ccys:
        return True
    mapped = country_to_ccy.get(e_country)
    return bool(mapped and mapped in ccys)


async def is_news_blocked(symbol: str, *, now: Optional[datetime] = None) -> NewsBlock:
    now = now or datetime.now(timezone.utc)
    window_before = timedelta(minutes=settings.NEWS_PAUSE_MINUTES_BEFORE)
    window_after = timedelta(minutes=settings.NEWS_PAUSE_MINUTES_AFTER)

    upcoming = await repo.upcoming_high_impact(
        window_minutes=settings.NEWS_PAUSE_MINUTES_BEFORE + 30
    )
    for ev in upcoming:
        if not symbol_affected_by(ev, symbol):
            continue
        delta = ev.ts - now
        if -window_after <= delta <= window_before:
            mins = int(delta.total_seconds() / 60)
            return NewsBlock(
                blocked=True,
                reason=f"HIGH news '{ev.event}' in {mins} min ({ev.currency})",
                event=ev,
            )
    return NewsBlock(blocked=False)


async def todays_pairs_to_avoid() -> Set[str]:
    """Symbols that have at least one HIGH event during the trading day."""
    events = await repo.todays_news(impact="HIGH")
    avoid: Set[str] = set()
    for sym in SYMBOL_CURRENCIES.keys():
        for ev in events:
            if symbol_affected_by(ev, sym):
                avoid.add(sym)
                break
    return avoid
