"""
Volume Profile / Auction Market Theory primitives.

Builds a price-bin distribution of traded volume from OHLCV data, then derives:
  - POC (Point of Control): bin with the highest volume
  - VAH/VAL: value area high/low (70% of volume around POC)
  - HVN / LVN: high / low volume nodes
  - Naked POCs: prior POCs that haven't been revisited
  - Acceptance / rejection: whether price closes back inside the VA
  - Delta: simplified buyer/seller imbalance using candle direction
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Tuple

import numpy as np
import pandas as pd


@dataclass
class VolumeProfile:
    bins: np.ndarray
    volumes: np.ndarray
    poc: float
    vah: float
    val: float
    hvn: List[float] = field(default_factory=list)
    lvn: List[float] = field(default_factory=list)
    total_volume: float = 0.0

    def as_dict(self) -> dict:
        return {
            "poc": self.poc, "vah": self.vah, "val": self.val,
            "hvn": self.hvn, "lvn": self.lvn,
            "total_volume": self.total_volume,
        }


def build_volume_profile(df: pd.DataFrame, bins: int = 40,
                         value_area: float = 0.70) -> VolumeProfile:
    if df.empty:
        empty = np.array([])
        return VolumeProfile(empty, empty, 0, 0, 0)

    lo, hi = float(df["low"].min()), float(df["high"].max())
    if hi <= lo:
        empty = np.array([])
        return VolumeProfile(empty, empty, lo, hi, lo)

    edges = np.linspace(lo, hi, bins + 1)
    centers = (edges[:-1] + edges[1:]) / 2.0
    vols = np.zeros(bins)
    vol_series = df["volume"].replace(0, 1.0).values  # synthetic for FX w/o vol
    # Distribute each candle's volume across the bins it covers
    highs = df["high"].values
    lows = df["low"].values
    for i in range(len(df)):
        lo_i, hi_i, v = lows[i], highs[i], vol_series[i]
        if hi_i <= lo_i:
            continue
        # bins the candle touches
        b_lo = max(0, int((lo_i - lo) / (hi - lo) * bins))
        b_hi = min(bins - 1, int((hi_i - lo) / (hi - lo) * bins))
        if b_hi <= b_lo:
            vols[b_lo] += v
            continue
        per = v / (b_hi - b_lo + 1)
        vols[b_lo:b_hi + 1] += per

    total = float(vols.sum())
    poc_idx = int(np.argmax(vols))
    poc = float(centers[poc_idx])

    # Value area: expand around POC until 70% of volume is contained
    target = total * value_area
    lo_idx = hi_idx = poc_idx
    acc = vols[poc_idx]
    while acc < target and (lo_idx > 0 or hi_idx < bins - 1):
        left = vols[lo_idx - 1] if lo_idx > 0 else -1
        right = vols[hi_idx + 1] if hi_idx < bins - 1 else -1
        if left >= right:
            lo_idx = max(0, lo_idx - 1)
            acc += max(0, left)
        else:
            hi_idx = min(bins - 1, hi_idx + 1)
            acc += max(0, right)
    val = float(centers[lo_idx])
    vah = float(centers[hi_idx])

    # HVN/LVN: local extrema in the bin distribution
    hvn, lvn = [], []
    for i in range(1, bins - 1):
        if vols[i] > vols[i - 1] and vols[i] > vols[i + 1] and vols[i] > total / bins * 1.5:
            hvn.append(float(centers[i]))
        if vols[i] < vols[i - 1] and vols[i] < vols[i + 1] and vols[i] < total / bins * 0.5:
            lvn.append(float(centers[i]))

    return VolumeProfile(
        bins=centers, volumes=vols, poc=poc, vah=vah, val=val,
        hvn=hvn, lvn=lvn, total_volume=total,
    )


def naked_pocs(profiles_per_day: List[Tuple[pd.Timestamp, VolumeProfile]],
               current_price: float, current_high: float,
               current_low: float) -> List[float]:
    """Return list of historical POCs that have not been retraced into."""
    naked: List[float] = []
    for _, vp in profiles_per_day:
        if vp.poc <= current_high and vp.poc >= current_low:
            continue
        naked.append(vp.poc)
    return naked


def candle_delta(df: pd.DataFrame) -> pd.Series:
    """Approximated delta when no L2 data: bullish candle volume positive, bearish negative."""
    direction = np.sign(df["close"] - df["open"])
    return direction * df["volume"]


def volume_imbalance(df: pd.DataFrame, window: int = 20) -> float:
    """Recent cumulative delta normalized by total volume in window."""
    d = candle_delta(df).tail(window)
    v = df["volume"].tail(window).sum()
    if v == 0:
        return 0.0
    return float(d.sum() / v)
