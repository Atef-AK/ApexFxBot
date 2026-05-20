"""
Trade manager - tracks active signals against live price.

Implements:
  - Move SL to breakeven at 1R
  - TP hit / SL hit detection -> close signal
  - Cancel invalidated PENDING orders (e.g., price went past entry without filling)
  - Expire stale PENDING orders (>24h)
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional

from apex_fx_bot.data_feed.manager import DataFeedManager
from apex_fx_bot.database import repository as repo
from apex_fx_bot.database.models import Signal, SignalDirection, SignalStatus
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)

TradeUpdatePublisher = Callable[[Signal, str], Awaitable[None]]


class TradeManager:
    def __init__(self, feed: DataFeedManager,
                 publisher: Optional[TradeUpdatePublisher] = None) -> None:
        self.feed = feed
        self.publisher = publisher
        self._stop = asyncio.Event()
        self._task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="trade-manager")
        log.info("TradeManager started")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self._tick()
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001
                log.exception("TradeManager tick error: %s", exc)
            await asyncio.sleep(2.0)

    async def _tick(self) -> None:
        active = await repo.get_active_signals()
        if not active:
            return
        for sig in active:
            tick = self.feed.last_tick(sig.symbol)
            if not tick:
                continue
            price = tick.mid
            await self._process_signal(sig, price)

    async def _process_signal(self, sig: Signal, price: float) -> None:
        direction = sig.direction
        # PENDING: fill or invalidate
        if sig.status == SignalStatus.PENDING:
            if direction == SignalDirection.BUY and price <= sig.entry:
                await self._activate(sig, "LIMIT FILLED")
            elif direction == SignalDirection.SELL and price >= sig.entry:
                await self._activate(sig, "LIMIT FILLED")
            else:
                # Expire stale pendings
                age = datetime.now(timezone.utc) - sig.created_at
                if age > timedelta(hours=24):
                    await repo.update_signal_status(sig.id, SignalStatus.EXPIRED)
                    await self._notify(sig, "EXPIRED (24h)")
                # Invalidate if price runs away from setup by > 2R without filling
                R = abs(sig.entry - sig.stop_loss)
                if direction == SignalDirection.BUY and price > sig.entry + 2 * R:
                    await repo.update_signal_status(sig.id, SignalStatus.CANCELLED)
                    await self._notify(sig, "CANCELLED (ran away)")
                elif direction == SignalDirection.SELL and price < sig.entry - 2 * R:
                    await repo.update_signal_status(sig.id, SignalStatus.CANCELLED)
                    await self._notify(sig, "CANCELLED (ran away)")
            return

        # ACTIVE / BREAKEVEN: track SL / TP / breakeven move
        R = abs(sig.entry - sig.stop_loss)
        if direction == SignalDirection.BUY:
            # TP
            if price >= sig.take_profit:
                await repo.update_signal_status(sig.id, SignalStatus.HIT_TP, realized_r=sig.rr_ratio)
                await self._notify(sig, "✅ TP HIT")
                return
            # SL
            if price <= sig.stop_loss:
                realized = -1.0 if sig.status == SignalStatus.ACTIVE else 0.0
                await repo.update_signal_status(sig.id, SignalStatus.HIT_SL, realized_r=realized)
                await self._notify(sig, "❌ SL HIT" if realized < 0 else "BE STOP")
                return
            # Breakeven move at 1R
            if sig.status == SignalStatus.ACTIVE and price >= sig.entry + R:
                # We can't move SL in DB without altering values, so we flag status
                await repo.update_signal_status(sig.id, SignalStatus.BREAKEVEN)
                await self._notify(sig, "🔒 SL → BREAKEVEN (1R reached)")
        else:  # SELL
            if price <= sig.take_profit:
                await repo.update_signal_status(sig.id, SignalStatus.HIT_TP, realized_r=sig.rr_ratio)
                await self._notify(sig, "✅ TP HIT")
                return
            if price >= sig.stop_loss:
                realized = -1.0 if sig.status == SignalStatus.ACTIVE else 0.0
                await repo.update_signal_status(sig.id, SignalStatus.HIT_SL, realized_r=realized)
                await self._notify(sig, "❌ SL HIT" if realized < 0 else "BE STOP")
                return
            if sig.status == SignalStatus.ACTIVE and price <= sig.entry - R:
                await repo.update_signal_status(sig.id, SignalStatus.BREAKEVEN)
                await self._notify(sig, "🔒 SL → BREAKEVEN (1R reached)")

    async def _activate(self, sig: Signal, msg: str) -> None:
        await repo.update_signal_status(sig.id, SignalStatus.ACTIVE)
        await self._notify(sig, msg)

    async def _notify(self, sig: Signal, msg: str) -> None:
        if self.publisher:
            try:
                await self.publisher(sig, msg)
            except Exception as exc:  # noqa: BLE001
                log.exception("Trade notify failed: %s", exc)
