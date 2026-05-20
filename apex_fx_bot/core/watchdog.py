"""
Watchdog - periodic health probe of the feed + engine.

If data is stale or engine has not ticked recently, attempts a soft recovery
(refresh history) and alerts admin via Telegram.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional

from apex_fx_bot.config.settings import settings
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


class Watchdog:
    def __init__(self, feed, engine, telegram=None) -> None:
        self.feed = feed
        self.engine = engine
        self.telegram = telegram
        self._stop = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self._consecutive_failures = 0

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="watchdog")
        log.info("Watchdog started (interval=%ds)", settings.WATCHDOG_INTERVAL_SECONDS)

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self._tick()
            except Exception as exc:  # noqa: BLE001
                log.exception("Watchdog tick error: %s", exc)
            await asyncio.sleep(settings.WATCHDOG_INTERVAL_SECONDS)

    async def _tick(self) -> None:
        now = datetime.now(timezone.utc)
        stale = [s for s, st in self.feed.states.items()
                 if st.is_stale(settings.STALE_DATA_THRESHOLD_SECONDS)]
        engine_stuck = (
            self.engine.last_loop_at is None
            or (now - self.engine.last_loop_at).total_seconds() > 120
        )

        if stale or engine_stuck:
            self._consecutive_failures += 1
            log.warning("Watchdog alarm: stale=%s, engine_stuck=%s, consecutive=%d",
                        stale, engine_stuck, self._consecutive_failures)
            # Soft recovery: refresh history (won't block - fire & forget)
            try:
                asyncio.create_task(self.feed.refresh_all_history())
            except Exception:  # noqa: BLE001
                pass
            if self._consecutive_failures == 3 and self.telegram:
                await self.telegram.send_alert(
                    "VPS Health Warning",
                    f"Stale symbols: {', '.join(stale) or 'none'}\n"
                    f"Engine stuck: {engine_stuck}",
                    admin_only=True,
                )
        else:
            if self._consecutive_failures >= 3 and self.telegram:
                await self.telegram.send_alert(
                    "VPS Health Recovered",
                    "All systems nominal.",
                    admin_only=True,
                )
            self._consecutive_failures = 0
