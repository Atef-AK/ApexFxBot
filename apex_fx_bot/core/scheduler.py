"""
APScheduler wrapper for periodic jobs (morning recap, calendar refresh,
daily performance roll-up).
"""
from __future__ import annotations

from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from apex_fx_bot.config.settings import settings
from apex_fx_bot.database import repository as repo
from apex_fx_bot.news_engine.calendar import refresh_calendar
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


class Scheduler:
    def __init__(self, telegram=None, feed=None) -> None:
        self.scheduler = AsyncIOScheduler(timezone=settings.TIMEZONE)
        self.telegram = telegram
        self.feed = feed

    def start(self) -> None:
        # Calendar refresh every 30 minutes
        self.scheduler.add_job(
            refresh_calendar, IntervalTrigger(minutes=30),
            id="calendar-refresh", replace_existing=True,
        )
        # Morning recap at 06:30 UTC (London pre-open) on weekdays
        if self.telegram:
            self.scheduler.add_job(
                self._send_recap,
                CronTrigger(hour=6, minute=30, day_of_week="mon-fri"),
                id="morning-recap", replace_existing=True,
            )
        # Daily performance roll-up at 22:00 UTC
        self.scheduler.add_job(
            self._daily_perf_rollup,
            CronTrigger(hour=22, minute=0, day_of_week="mon-fri"),
            id="daily-perf", replace_existing=True,
        )
        self.scheduler.start()
        log.info("Scheduler started with %d jobs", len(self.scheduler.get_jobs()))

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    async def _send_recap(self) -> None:
        try:
            await self.telegram.send_morning_recap()
        except Exception as exc:  # noqa: BLE001
            log.exception("Morning recap failed: %s", exc)

    async def _daily_perf_rollup(self) -> None:
        # Aggregate today's closed signals
        from apex_fx_bot.database.session import get_session
        from apex_fx_bot.database.models import Signal, SignalStatus
        from sqlalchemy import select

        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        async with get_session() as s:
            res = await s.execute(
                select(Signal).where(Signal.created_at >= today)
            )
            rows = res.scalars().all()

        total = len(rows)
        wins = sum(1 for r in rows if r.status == SignalStatus.HIT_TP)
        losses = sum(1 for r in rows if r.status == SignalStatus.HIT_SL and (r.realized_r or 0) < 0)
        bes = sum(1 for r in rows if r.status == SignalStatus.HIT_SL and (r.realized_r or 0) == 0)
        r_total = sum((r.realized_r or 0) for r in rows)
        wr = (wins / total) if total else 0.0
        await repo.upsert_daily_perf(
            today, total_signals=total, wins=wins, losses=losses,
            breakevens=bes, win_rate=wr, realized_r_total=r_total,
            realized_pnl_usd=r_total * settings.MAX_RISK_USD,
        )
        log.info("Daily perf: trades=%d WR=%.2f%% R=%.2f", total, wr * 100, r_total)
        if self.telegram and total:
            await self.telegram.send_alert(
                "📊 Daily Performance",
                f"Trades: {total}\nWins: {wins} | Losses: {losses} | BE: {bes}\n"
                f"Win rate: {wr*100:.1f}%\nR total: {r_total:+.2f}",
                admin_only=False,
            )
