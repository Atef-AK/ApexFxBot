"""
Repository layer: high-level data access for the rest of the app.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional, Sequence

from sqlalchemy import and_, desc, select, update

from apex_fx_bot.database.models import (
    Candle, ErrorLog, NewsEvent, PerformanceMetric, Signal, SignalStatus,
    BotState, MarketSnapshot,
)
from apex_fx_bot.database.session import get_session
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


# --------------------------------------------------------------------- Signals
async def save_signal(signal: Signal) -> Signal:
    async with get_session() as s:
        s.add(signal)
        await s.flush()
        await s.refresh(signal)
        return signal


async def update_signal_status(signal_id: int, status: SignalStatus,
                               realized_r: Optional[float] = None) -> None:
    async with get_session() as s:
        stmt = (
            update(Signal)
            .where(Signal.id == signal_id)
            .values(
                status=status,
                realized_r=realized_r,
                closed_at=datetime.now(timezone.utc)
                if status in {SignalStatus.HIT_TP, SignalStatus.HIT_SL,
                              SignalStatus.CANCELLED, SignalStatus.EXPIRED}
                else None,
            )
        )
        await s.execute(stmt)


async def get_active_signals() -> Sequence[Signal]:
    async with get_session() as s:
        res = await s.execute(
            select(Signal).where(
                Signal.status.in_([SignalStatus.PENDING, SignalStatus.ACTIVE,
                                   SignalStatus.BREAKEVEN])
            )
        )
        return res.scalars().all()


async def signals_today_count() -> int:
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    async with get_session() as s:
        res = await s.execute(
            select(Signal).where(Signal.created_at >= today)
        )
        return len(res.scalars().all())


async def latest_signal_for(symbol: str) -> Optional[Signal]:
    async with get_session() as s:
        res = await s.execute(
            select(Signal).where(Signal.symbol == symbol)
            .order_by(desc(Signal.created_at)).limit(1)
        )
        return res.scalar_one_or_none()


# ---------------------------------------------------------------------- News
async def bulk_upsert_news(events: List[NewsEvent]) -> int:
    if not events:
        return 0
    async with get_session() as s:
        # Naive de-dup by (ts,event,currency)
        for ev in events:
            existing = await s.execute(
                select(NewsEvent).where(
                    and_(NewsEvent.ts == ev.ts,
                         NewsEvent.event == ev.event,
                         NewsEvent.currency == ev.currency)
                )
            )
            if existing.scalar_one_or_none() is None:
                s.add(ev)
        return len(events)


async def upcoming_high_impact(window_minutes: int = 120) -> Sequence[NewsEvent]:
    now = datetime.now(timezone.utc)
    end = now + timedelta(minutes=window_minutes)
    async with get_session() as s:
        res = await s.execute(
            select(NewsEvent).where(
                and_(NewsEvent.ts >= now,
                     NewsEvent.ts <= end,
                     NewsEvent.impact == "HIGH")
            ).order_by(NewsEvent.ts)
        )
        return res.scalars().all()


async def todays_news(impact: Optional[str] = None) -> Sequence[NewsEvent]:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    async with get_session() as s:
        stmt = select(NewsEvent).where(and_(NewsEvent.ts >= start, NewsEvent.ts < end))
        if impact:
            stmt = stmt.where(NewsEvent.impact == impact)
        res = await s.execute(stmt.order_by(NewsEvent.ts))
        return res.scalars().all()


# --------------------------------------------------------------------- State
async def set_state(key: str, value: dict) -> None:
    async with get_session() as s:
        existing = await s.get(BotState, key)
        if existing:
            existing.value = value
        else:
            s.add(BotState(key=key, value=value))


async def get_state(key: str) -> Optional[dict]:
    async with get_session() as s:
        row = await s.get(BotState, key)
        return row.value if row else None


# --------------------------------------------------------------------- Errors
async def log_error(module: str, level: str, message: str, tb: str = "") -> None:
    async with get_session() as s:
        s.add(ErrorLog(module=module, level=level, message=message, traceback=tb))


# ------------------------------------------------------------------- Candles
async def save_candles(candles: List[Candle]) -> None:
    if not candles:
        return
    async with get_session() as s:
        s.add_all(candles)


# ------------------------------------------------------------- Market snapshot
async def save_snapshot(symbol: str, timeframe: str, payload: dict,
                        signal_id: Optional[int] = None) -> None:
    async with get_session() as s:
        s.add(MarketSnapshot(
            symbol=symbol, timeframe=timeframe, payload=payload, signal_id=signal_id
        ))


# --------------------------------------------------------------- Performance
async def upsert_daily_perf(day: datetime, **fields) -> None:
    async with get_session() as s:
        res = await s.execute(select(PerformanceMetric).where(PerformanceMetric.day == day))
        row = res.scalar_one_or_none()
        if row:
            for k, v in fields.items():
                setattr(row, k, v)
        else:
            s.add(PerformanceMetric(day=day, **fields))
