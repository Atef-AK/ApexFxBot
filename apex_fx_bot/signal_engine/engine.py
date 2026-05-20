"""
SignalEngine - the orchestrator.

For every symbol on every analysis tick:
  1. Pull latest candles per TF from DataFeedManager
  2. Run SMC + ICT analysis
  3. Score confluences (multi-TF)
  4. Apply news filter
  5. Apply exposure / cap filters
  6. Compute position size
  7. If confidence >= threshold -> publish signal (Telegram + DB)
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Awaitable, Callable, Dict, List, Optional

from apex_fx_bot.config.settings import settings
from apex_fx_bot.data_feed.manager import DataFeedManager
from apex_fx_bot.database import repository as repo
from apex_fx_bot.database.models import Signal, SignalDirection, SignalStatus
from apex_fx_bot.news_engine.filter import is_news_blocked
from apex_fx_bot.risk_management.exposure import can_open_new_signal
from apex_fx_bot.risk_management.sizing import calc_position
from apex_fx_bot.signal_engine.confluence import (
    ConfluenceReport, build_confluence, enrich_with_indicators,
)
from apex_fx_bot.smc.engine import analyze_symbol
from apex_fx_bot.utils.logging_config import get_logger
from apex_fx_bot.utils.time_utils import current_session, is_weekend

log = get_logger(__name__)


SignalPublisher = Callable[[Signal], Awaitable[None]]


class SignalEngine:
    def __init__(self, feed: DataFeedManager,
                 publisher: Optional[SignalPublisher] = None) -> None:
        self.feed = feed
        self.publisher = publisher
        self._last_signal_ts: Dict[str, datetime] = {}
        self._cooldown_seconds = 60 * 30  # 30 min cooldown per symbol
        self._stop = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self.paused: bool = False
        self.last_loop_at: Optional[datetime] = None

    # ----------------------------------------------------- Lifecycle
    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="signal-loop")
        log.info("SignalEngine started (refresh=%ds, min_conf=%d)",
                 settings.ANALYSIS_REFRESH_SECONDS, settings.MIN_CONFIDENCE)

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        log.info("SignalEngine stopped")

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.last_loop_at = datetime.now(timezone.utc)
                if self.paused:
                    await asyncio.sleep(settings.ANALYSIS_REFRESH_SECONDS)
                    continue
                if is_weekend():
                    await asyncio.sleep(60)
                    continue
                await self._scan_all()
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001
                log.exception("SignalEngine loop error: %s", exc)
            await asyncio.sleep(settings.ANALYSIS_REFRESH_SECONDS)

    # -------------------------------------------------- Scanning core
    async def _scan_all(self) -> None:
        sess = current_session()
        if sess not in settings.SESSIONS_ALLOWED:
            return

        ok, reason = await can_open_new_signal()
        if not ok:
            log.debug("Exposure gate blocks scan: %s", reason)
            return

        for symbol in self.feed.symbols:
            try:
                await self._scan_symbol(symbol)
            except Exception as exc:  # noqa: BLE001
                log.exception("scan_symbol %s failed: %s", symbol, exc)

    async def _scan_symbol(self, symbol: str) -> None:
        # Cooldown
        last = self._last_signal_ts.get(symbol)
        if last and (datetime.now(timezone.utc) - last).total_seconds() < self._cooldown_seconds:
            return

        # News gate
        block = await is_news_blocked(symbol)
        if block.blocked:
            log.debug("[%s] news-blocked: %s", symbol, block.reason)
            return

        # Pull candles for all configured TFs
        candles_by_tf = {}
        for tf in settings.TIMEFRAMES:
            df = self.feed.get_candles(symbol, tf)
            if df is None or len(df) < 100:
                return  # need enough data
            candles_by_tf[tf] = df

        # Run SMC analysis
        sa = analyze_symbol(candles_by_tf, symbol)
        rep = build_confluence(symbol, sa)
        if rep is None:
            return

        # Indicator confluences
        rep = enrich_with_indicators(rep, candles_by_tf["5M"], candles_by_tf["15M"])

        if rep.score < settings.MIN_CONFIDENCE:
            log.debug("[%s] score %d < min %d", symbol, rep.score,
                      settings.MIN_CONFIDENCE)
            return

        # Sizing
        ps = calc_position(symbol, rep.entry, rep.stop, rep.target)
        if not ps.ok:
            log.info("[%s] sizing rejected: %s", symbol, ps.reason)
            return

        await self._emit_signal(symbol, rep, ps)

    async def _emit_signal(self, symbol: str, rep: ConfluenceReport, ps) -> None:
        sig = Signal(
            symbol=symbol,
            direction=SignalDirection(rep.direction),
            order_type="LIMIT",
            entry=rep.entry,
            stop_loss=rep.stop,
            take_profit=rep.target,
            lot_size=ps.lot_size,
            risk_usd=ps.risk_usd,
            rr_ratio=ps.rr_ratio,
            confidence=int(rep.score),
            session=current_session(),
            reasoning=rep.reason_text(),
            confluences={c.name: c.weight for c in rep.items},
            status=SignalStatus.PENDING,
        )
        saved = await repo.save_signal(sig)
        self._last_signal_ts[symbol] = datetime.now(timezone.utc)
        log.info("[%s] SIGNAL #%d %s entry=%.5f sl=%.5f tp=%.5f conf=%d lots=%.2f",
                 symbol, saved.id, rep.direction, rep.entry, rep.stop, rep.target,
                 rep.score, ps.lot_size)

        # Snapshot for audit
        await repo.save_snapshot(
            symbol=symbol,
            timeframe="multi",
            payload={
                "setup_kind": rep.setup_kind,
                "htf_bias": rep.htf_bias.value if rep.htf_bias else None,
                "session": current_session(),
                "score": rep.score,
                "confluences": {c.name: c.weight for c in rep.items},
            },
            signal_id=saved.id,
        )

        if self.publisher:
            try:
                await self.publisher(saved)
            except Exception as exc:  # noqa: BLE001
                log.exception("Publisher failed for signal %d: %s", saved.id, exc)
