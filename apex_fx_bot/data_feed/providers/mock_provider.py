"""
Mock provider - generates realistic synthetic OHLCV + ticks.
Used for local development, testing, and as a fallback if real APIs fail.
"""
from __future__ import annotations

import asyncio
import math
import random
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Dict, List

import numpy as np
import pandas as pd

from apex_fx_bot.data_feed.base import (
    MarketDataProvider, TIMEFRAME_TO_MINUTES, Tick,
)
from apex_fx_bot.utils.logging_config import get_logger
from apex_fx_bot.utils.symbols import get_spec

log = get_logger(__name__)

# Realistic anchor prices for the synthetic feed.
ANCHOR_PRICES: Dict[str, float] = {
    "EURUSD": 1.0850, "GBPUSD": 1.2700, "USDJPY": 150.00,
    "GBPJPY": 191.00, "EURJPY": 163.00, "AUDUSD": 0.6650,
    "NZDUSD": 0.6100, "USDCAD": 1.3550, "USDCHF": 0.8850,
    "XAUUSD": 2400.0, "US30": 40000.0, "NAS100": 18000.0,
    "SPX500": 5400.0,
}


class MockProvider(MarketDataProvider):
    name = "mock"

    def __init__(self) -> None:
        self._connected = False
        self._prices: Dict[str, float] = {}

    async def connect(self) -> None:
        self._connected = True
        log.info("MockProvider connected (synthetic feed)")

    async def disconnect(self) -> None:
        self._connected = False

    async def get_historical(
        self, symbol: str, timeframe: str, limit: int = 500
    ) -> pd.DataFrame:
        spec = get_spec(symbol)
        anchor = ANCHOR_PRICES.get(symbol, 1.0)
        tf_min = TIMEFRAME_TO_MINUTES.get(timeframe, 60)
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        idx = pd.date_range(end=now, periods=limit, freq=f"{tf_min}min", tz="UTC")

        # Geometric Brownian-ish walk with trend regimes
        rng = np.random.default_rng(seed=hash((symbol, timeframe)) & 0xFFFFFFFF)
        vol = spec.pip_size * 30 * math.sqrt(tf_min / 60.0)
        returns = rng.normal(loc=0.0, scale=vol, size=limit)
        trend = np.cumsum(rng.normal(0, vol * 0.2, size=limit))
        path = anchor + np.cumsum(returns) + trend * 0.3
        path = np.clip(path, anchor * 0.5, anchor * 1.5)

        opens = path
        closes = path + rng.normal(0, vol * 0.5, size=limit)
        highs = np.maximum(opens, closes) + np.abs(rng.normal(0, vol, size=limit))
        lows = np.minimum(opens, closes) - np.abs(rng.normal(0, vol, size=limit))
        volumes = rng.integers(500, 5000, size=limit).astype(float)

        df = pd.DataFrame(
            {"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes},
            index=idx,
        )
        self._prices[symbol] = float(closes[-1])
        return df

    async def stream_ticks(self, symbols: List[str]) -> AsyncIterator[Tick]:
        for s in symbols:
            if s not in self._prices:
                self._prices[s] = ANCHOR_PRICES.get(s, 1.0)
        while self._connected:
            for sym in symbols:
                spec = get_spec(sym)
                step = spec.pip_size * random.uniform(-2, 2)
                self._prices[sym] = max(0.0001, self._prices[sym] + step)
                price = self._prices[sym]
                spread = spec.pip_size * random.uniform(0.5, 2.0)
                yield Tick(
                    symbol=sym,
                    ts=datetime.now(timezone.utc),
                    bid=price - spread / 2,
                    ask=price + spread / 2,
                    last=price,
                    volume=random.uniform(0.1, 5.0),
                )
            await asyncio.sleep(0.5)
