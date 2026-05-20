"""
Market structure detection: swing highs/lows, BOS, CHoCH, MSS.

These are the foundation of every ICT/SMC concept downstream.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import List, Optional

import numpy as np
import pandas as pd


class Trend(str, Enum):
    BULL = "BULL"
    BEAR = "BEAR"
    RANGE = "RANGE"


@dataclass
class SwingPoint:
    idx: int
    ts: pd.Timestamp
    price: float
    kind: str  # "HIGH" | "LOW"


@dataclass
class StructureEvent:
    idx: int
    ts: pd.Timestamp
    price: float
    kind: str  # "BOS_UP" | "BOS_DOWN" | "CHOCH_UP" | "CHOCH_DOWN"


def find_swings(df: pd.DataFrame, lookback: int = 3) -> List[SwingPoint]:
    """Fractal-style swing detection: a swing high is a bar whose high is
    strictly greater than the highs of `lookback` bars on each side."""
    swings: List[SwingPoint] = []
    highs = df["high"].values
    lows = df["low"].values
    idx_arr = df.index
    n = len(df)
    for i in range(lookback, n - lookback):
        window_h = highs[i - lookback:i + lookback + 1]
        window_l = lows[i - lookback:i + lookback + 1]
        if highs[i] == window_h.max() and (window_h == highs[i]).sum() == 1:
            swings.append(SwingPoint(i, idx_arr[i], float(highs[i]), "HIGH"))
        if lows[i] == window_l.min() and (window_l == lows[i]).sum() == 1:
            swings.append(SwingPoint(i, idx_arr[i], float(lows[i]), "LOW"))
    return swings


def detect_structure_events(df: pd.DataFrame, swings: List[SwingPoint]
                            ) -> List[StructureEvent]:
    """Walk forward in time. A BOS is when price closes beyond the most recent
    swing in the prevailing direction. A CHoCH is the first break against the
    current trend."""
    events: List[StructureEvent] = []
    if not swings:
        return events

    last_high: Optional[SwingPoint] = None
    last_low: Optional[SwingPoint] = None
    trend: Trend = Trend.RANGE
    closes = df["close"].values
    idx_arr = df.index

    swings_sorted = sorted(swings, key=lambda s: s.idx)
    s_pointer = 0

    for i in range(len(df)):
        # ingest new swings up to bar i
        while s_pointer < len(swings_sorted) and swings_sorted[s_pointer].idx <= i:
            sp = swings_sorted[s_pointer]
            if sp.kind == "HIGH":
                last_high = sp
            else:
                last_low = sp
            s_pointer += 1

        c = closes[i]
        if last_high and c > last_high.price and (last_high.idx < i):
            kind = "CHOCH_UP" if trend == Trend.BEAR else "BOS_UP"
            events.append(StructureEvent(i, idx_arr[i], c, kind))
            trend = Trend.BULL
            last_high = SwingPoint(i, idx_arr[i], c, "HIGH")  # invalidate
        elif last_low and c < last_low.price and (last_low.idx < i):
            kind = "CHOCH_DOWN" if trend == Trend.BULL else "BOS_DOWN"
            events.append(StructureEvent(i, idx_arr[i], c, kind))
            trend = Trend.BEAR
            last_low = SwingPoint(i, idx_arr[i], c, "LOW")
    return events


def current_trend(events: List[StructureEvent]) -> Trend:
    if not events:
        return Trend.RANGE
    last = events[-1]
    return Trend.BULL if last.kind.endswith("UP") else Trend.BEAR


def equal_levels(swings: List[SwingPoint], tolerance_pct: float = 0.0008
                 ) -> List[List[SwingPoint]]:
    """Return clusters of swings at near-equal prices (liquidity pools)."""
    clusters: List[List[SwingPoint]] = []
    for kind in ("HIGH", "LOW"):
        same = sorted([s for s in swings if s.kind == kind], key=lambda x: x.price)
        i = 0
        while i < len(same):
            cluster = [same[i]]
            j = i + 1
            while j < len(same) and abs(same[j].price - cluster[0].price) / cluster[0].price <= tolerance_pct:
                cluster.append(same[j])
                j += 1
            if len(cluster) >= 2:
                clusters.append(cluster)
            i = j
    return clusters
