"""
Economic calendar fetcher with multiple providers + a news filter.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

import httpx

from apex_fx_bot.config.settings import settings
from apex_fx_bot.database.models import NewsEvent
from apex_fx_bot.database import repository as repo
from apex_fx_bot.utils.logging_config import get_logger
from apex_fx_bot.utils.retry import async_retry

log = get_logger(__name__)


HIGH_IMPACT_KEYWORDS = (
    "FOMC", "Federal Reserve", "Interest Rate", "CPI", "Core CPI", "PCE",
    "Nonfarm", "NFP", "Unemployment", "GDP", "Retail Sales",
    "ECB", "BoE", "BoJ", "SNB", "RBA", "BoC",
    "Powell", "Lagarde", "Bailey",
    "PMI", "ISM", "PPI",
)


def keyword_impact(event_name: str) -> str:
    name = event_name.upper()
    for kw in HIGH_IMPACT_KEYWORDS:
        if kw.upper() in name:
            return "HIGH"
    return "MEDIUM"


class NewsProviderBase:
    name: str = "base"
    async def fetch(self, days: int = 2) -> List[NewsEvent]: ...


class FinnhubCalendar(NewsProviderBase):
    name = "finnhub"

    async def fetch(self, days: int = 2) -> List[NewsEvent]:
        if not settings.FINNHUB_API_KEY:
            log.warning("FINNHUB_API_KEY not set - skipping Finnhub calendar")
            return []
        start = datetime.now(timezone.utc).date()
        end = start + timedelta(days=days)
        params = {
            "from": start.isoformat(),
            "to": end.isoformat(),
            "token": settings.FINNHUB_API_KEY,
        }
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get("https://finnhub.io/api/v1/calendar/economic", params=params)
            r.raise_for_status()
            data = r.json().get("economicCalendar", []) or []
        events: List[NewsEvent] = []
        for it in data:
            try:
                ts = datetime.fromisoformat(it["time"].replace("Z", "+00:00"))
            except Exception:  # noqa: BLE001
                continue
            impact_raw = (it.get("impact") or "").upper()
            impact = impact_raw if impact_raw in ("LOW", "MEDIUM", "HIGH") \
                else keyword_impact(it.get("event", ""))
            events.append(NewsEvent(
                ts=ts.astimezone(timezone.utc),
                country=it.get("country", ""),
                currency=(it.get("country", "") or "")[:3].upper(),
                event=it.get("event", "")[:255],
                impact=impact,
                actual=str(it.get("actual", ""))[:64] or None,
                forecast=str(it.get("estimate", ""))[:64] or None,
                previous=str(it.get("prev", ""))[:64] or None,
                source="finnhub",
            ))
        return events


class TradingEconomicsCalendar(NewsProviderBase):
    name = "tradingeconomics"

    async def fetch(self, days: int = 2) -> List[NewsEvent]:
        key = settings.TRADINGECONOMICS_API_KEY
        if not key:
            log.warning("TRADINGECONOMICS_API_KEY not set - skipping")
            return []
        start = datetime.now(timezone.utc).date()
        end = start + timedelta(days=days)
        url = (f"https://api.tradingeconomics.com/calendar/country/all/"
               f"{start.isoformat()}/{end.isoformat()}")
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(url, params={"c": key, "format": "json"})
            r.raise_for_status()
            data = r.json()
        events: List[NewsEvent] = []
        for it in data:
            try:
                ts = datetime.fromisoformat(it["Date"].replace("Z", "+00:00"))
            except Exception:  # noqa: BLE001
                continue
            imp = it.get("Importance", 1)
            impact = "HIGH" if imp >= 3 else "MEDIUM" if imp == 2 else "LOW"
            events.append(NewsEvent(
                ts=ts.astimezone(timezone.utc),
                country=it.get("Country", ""),
                currency=(it.get("Currency") or "")[:8],
                event=(it.get("Event") or "")[:255],
                impact=impact,
                actual=str(it.get("Actual", ""))[:64] or None,
                forecast=str(it.get("Forecast", ""))[:64] or None,
                previous=str(it.get("Previous", ""))[:64] or None,
                source="tradingeconomics",
            ))
        return events


class MockCalendar(NewsProviderBase):
    name = "mock"

    async def fetch(self, days: int = 2) -> List[NewsEvent]:
        # Returns one upcoming HIGH event so the filter is exercised end-to-end.
        return [
            NewsEvent(
                ts=datetime.now(timezone.utc) + timedelta(hours=6),
                country="US", currency="USD", event="Mock CPI",
                impact="HIGH", source="mock",
            ),
        ]


def build_calendar() -> NewsProviderBase:
    p = settings.NEWS_PROVIDER
    if p == "finnhub":
        return FinnhubCalendar()
    if p == "tradingeconomics":
        return TradingEconomicsCalendar()
    return MockCalendar()


@async_retry(exceptions=(httpx.HTTPError,), attempts=3, base_delay=3.0)
async def refresh_calendar(days: int = 2) -> int:
    provider = build_calendar()
    events = await provider.fetch(days=days)
    n = await repo.bulk_upsert_news(events)
    log.info("Calendar refreshed: %d events from %s", n, provider.name)
    return n
