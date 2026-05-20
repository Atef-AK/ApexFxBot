"""
DataFeedManager - the single source of truth for live market state.

Maintains:
  - in-memory rolling OHLCV per (symbol, timeframe)
  - last tick per symbol
  - auto-refresh of historical candles on a schedule
  - resilient tick stream with reconnect via the provider
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Dict, List, Optional

import pandas as pd

from apex_fx_bot.config.settings import settings
from apex_fx_bot.data_feed.base import MarketDataProvider, MarketState, Tick, TIMEFRAME_TO_MINUTES
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


class DataFeedManager:
    def __init__(self, provider: MarketDataProvider,
                 symbols: List[str], timeframes: List[str]) -> None:
        self.provider = provider
        self.symbols = symbols
        self.timeframes = timeframes
        self.states: Dict[str, MarketState] = {s: MarketState(symbol=s) for s in symbols}
        self._tasks: List[asyncio.Task] = []
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------- Lifecycle
    async def start(self) -> None:
        await self.provider.connect()
        # 1) Initial historical load
        await self.refresh_all_history()
        # 2) Background tasks
        self._tasks.append(asyncio.create_task(self._tick_loop(), name="tick-loop"))
        self._tasks.append(asyncio.create_task(self._refresh_loop(), name="refresh-loop"))
        log.info("DataFeedManager started: %d symbols x %d TFs",
                 len(self.symbols), len(self.timeframes))

    async def stop(self) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.provider.disconnect()
        log.info("DataFeedManager stopped")

    # --------------------------------------------------------- Public API
    def get_state(self, symbol: str) -> Optional[MarketState]:
        return self.states.get(symbol)

    def get_candles(self, symbol: str, timeframe: str) -> Optional[pd.DataFrame]:
        st = self.states.get(symbol)
        if not st:
            return None
        return st.candles.get(timeframe)

    def last_tick(self, symbol: str) -> Optional[Tick]:
        st = self.states.get(symbol)
        return st.last_tick if st else None

    # ------------------------------------------------------ Internal jobs
    async def refresh_all_history(self) -> None:
        async with self._lock:
            tasks = []
            for sym in self.symbols:
                for tf in self.timeframes:
                    tasks.append(self._refresh_one(sym, tf))
            results = await asyncio.gather(*tasks, return_exceptions=True)
            ok = sum(1 for r in results if not isinstance(r, Exception))
            log.info("History refresh complete: %d/%d OK", ok, len(results))

    async def _refresh_one(self, symbol: str, timeframe: str) -> None:
        try:
            df = await self.provider.get_historical(
                symbol, timeframe, limit=settings.HISTORY_BARS
            )
            if df is None or df.empty:
                log.warning("Empty candles for %s %s", symbol, timeframe)
                return
            st = self.states[symbol]
            st.candles[timeframe] = df.tail(settings.HISTORY_BARS)
            st.last_update = datetime.now(timezone.utc)
        except Exception as exc:  # noqa: BLE001
            log.error("Refresh failed %s %s: %s", symbol, timeframe, exc)

    async def _refresh_loop(self) -> None:
        # Refresh each TF on its own cadence (about every 1/4 of bar length, capped)
        while not self._stop.is_set():
            for tf in self.timeframes:
                tf_min = TIMEFRAME_TO_MINUTES.get(tf, 60)
                cadence = max(15, min(tf_min * 60 // 4, 600))
                if int(asyncio.get_event_loop().time()) % cadence < settings.ANALYSIS_REFRESH_SECONDS:
                    for sym in self.symbols:
                        await self._refresh_one(sym, tf)
            await asyncio.sleep(settings.ANALYSIS_REFRESH_SECONDS)

    async def _tick_loop(self) -> None:
        # Provider handles its own reconnect internally; we just consume.
        try:
            async for tick in self.provider.stream_ticks(self.symbols):
                st = self.states.get(tick.symbol)
                if not st:
                    continue
                st.last_tick = tick
                st.last_update = tick.ts
                self._update_current_candle(tick)
        except asyncio.CancelledError:
            return
        except Exception as exc:  # noqa: BLE001
            log.exception("Tick loop crashed: %s", exc)

    def _update_current_candle(self, tick: Tick) -> None:
        """Update the in-progress candle of the smallest configured timeframe."""
        st = self.states.get(tick.symbol)
        if not st:
            return
        for tf in self.timeframes:
            df = st.candles.get(tf)
            if df is None or df.empty:
                continue
            tf_min = TIMEFRAME_TO_MINUTES.get(tf, 60)
            bar_start = tick.ts.replace(second=0, microsecond=0)
            bar_start = bar_start.replace(minute=(bar_start.minute // tf_min) * tf_min)
            last_idx = df.index[-1]
            if last_idx == bar_start:
                df.loc[last_idx, "high"] = max(df.loc[last_idx, "high"], tick.last)
                df.loc[last_idx, "low"] = min(df.loc[last_idx, "low"], tick.last)
                df.loc[last_idx, "close"] = tick.last
                df.loc[last_idx, "volume"] = df.loc[last_idx, "volume"] + tick.volume
            elif bar_start > last_idx:
                new_row = pd.DataFrame(
                    {"open": [tick.last], "high": [tick.last], "low": [tick.last],
                     "close": [tick.last], "volume": [tick.volume]},
                    index=[bar_start],
                )
                st.candles[tf] = pd.concat([df, new_row]).tail(settings.HISTORY_BARS)
