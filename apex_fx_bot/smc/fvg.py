"""
Fair Value Gap (FVG) / Imbalance detection.

Bullish FVG: a 3-bar formation where bar[i-1].high < bar[i+1].low.
Bearish FVG: a 3-bar formation where bar[i-1].low > bar[i+1].high.

We track whether each FVG has been filled (wick tagged inside the zone).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import pandas as pd


@dataclass
class FVG:
    direction: str  # "BULL" | "BEAR"
    top: float
    bottom: float
    idx: int
    ts: pd.Timestamp
    filled: bool = False
    mid_filled: bool = False  # 50% fill (CE)

    @property
    def ce(self) -> float:
        return (self.top + self.bottom) / 2.0


def detect_fvgs(df: pd.DataFrame) -> List[FVG]:
    fvgs: List[FVG] = []
    if len(df) < 3:
        return fvgs
    h, l = df["high"].values, df["low"].values
    idx = df.index
    for i in range(1, len(df) - 1):
        # bullish FVG
        if h[i - 1] < l[i + 1]:
            fvgs.append(FVG(
                direction="BULL",
                top=float(l[i + 1]),
                bottom=float(h[i - 1]),
                idx=i,
                ts=idx[i],
            ))
        # bearish FVG
        if l[i - 1] > h[i + 1]:
            fvgs.append(FVG(
                direction="BEAR",
                top=float(l[i - 1]),
                bottom=float(h[i + 1]),
                idx=i,
                ts=idx[i],
            ))

    # Mark filled / mid_filled by walking forward
    for fvg in fvgs:
        for k in range(fvg.idx + 1, len(df)):
            hi, lo = h[k], l[k]
            if fvg.direction == "BULL":
                if lo <= fvg.ce:
                    fvg.mid_filled = True
                if lo <= fvg.bottom:
                    fvg.filled = True
                    break
            else:
                if hi >= fvg.ce:
                    fvg.mid_filled = True
                if hi >= fvg.top:
                    fvg.filled = True
                    break
    return fvgs


def active_fvgs(fvgs: List[FVG]) -> List[FVG]:
    return [f for f in fvgs if not f.filled]


def nearest_fvg(fvgs: List[FVG], price: float, direction: str) -> Optional[FVG]:
    cands = [f for f in fvgs if not f.filled and f.direction == direction]
    if not cands:
        return None
    if direction == "BULL":
        # bullish FVG below current price
        below = [f for f in cands if f.top <= price]
        return max(below, key=lambda f: f.top) if below else None
    else:
        above = [f for f in cands if f.bottom >= price]
        return min(above, key=lambda f: f.bottom) if above else None
