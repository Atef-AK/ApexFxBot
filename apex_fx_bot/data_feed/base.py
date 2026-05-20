"""
Abstract base class for market data providers.

A provider must be able to:
  * fetch historical OHLCV for (symbol, timeframe, lookback)
  * stream live tick or 1m bar updates via async generator

The DataFeedManager normalizes everything into a unified MarketState that
analysis modules consume.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import AsyncIterator, Dict, List, Optional

import pandas as pd


TIMEFRAME_TO_MINUTES = {
    "1M": 1, "5M": 5, "15M": 15, "30M": 30,
    "1H": 60, "4H": 240, "1D": 1440,
}


@dataclass
class Tick:
    symbol: str
    ts: datetime
    bid: float
    ask: float
    last: float
    volume: float = 0.0

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def spread(self) -> float:
        return self.ask - self.bid


@dataclass
class MarketState:
    """Latest known state of a single symbol across all timeframes."""
    symbol: str
    last_tick: Optional[Tick] = None
    candles: Dict[str, pd.DataFrame] = field(default_factory=dict)
    last_update: Optional[datetime] = None

    def is_stale(self, threshold_seconds: int) -> bool:
        if self.last_update is None:
            return True
        now = datetime.now(timezone.utc)
        last = self.last_update if self.last_update.tzinfo else self.last_update.replace(tzinfo=timezone.utc)
        delta = (now - last).total_seconds()
        return delta > threshold_seconds


class MarketDataProvider(abc.ABC):
    name: str = "base"

    @abc.abstractmethod
    async def connect(self) -> None: ...

    @abc.abstractmethod
    async def disconnect(self) -> None: ...

    @abc.abstractmethod
    async def get_historical(
        self, symbol: str, timeframe: str, limit: int = 500
    ) -> pd.DataFrame:
        """Return DataFrame indexed by UTC timestamp with columns: open, high, low, close, volume."""

    @abc.abstractmethod
    async def stream_ticks(self, symbols: List[str]) -> AsyncIterator[Tick]:
        """Yield ticks as they arrive."""
