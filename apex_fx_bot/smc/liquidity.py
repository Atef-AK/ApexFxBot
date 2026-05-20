"""
Liquidity engineering: pools, sweeps, inducement, premium/discount.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

import pandas as pd

from apex_fx_bot.smc.structure import SwingPoint, equal_levels


@dataclass
class LiquidityPool:
    direction: str  # "BSL" buyside (above highs) | "SSL" sellside (below lows)
    price: float
    touches: int
    last_ts: pd.Timestamp
    swept: bool = False
    sweep_ts: Optional[pd.Timestamp] = None


@dataclass
class LiquiditySweep:
    direction: str  # "BSL_SWEEP" | "SSL_SWEEP"
    idx: int
    ts: pd.Timestamp
    price: float
    pool_price: float


def build_liquidity_pools(swings: List[SwingPoint],
                          tolerance_pct: float = 0.0008) -> List[LiquidityPool]:
    pools: List[LiquidityPool] = []
    for cluster in equal_levels(swings, tolerance_pct=tolerance_pct):
        kind = cluster[0].kind
        avg_price = sum(s.price for s in cluster) / len(cluster)
        last_ts = max(s.ts for s in cluster)
        pools.append(LiquidityPool(
            direction="BSL" if kind == "HIGH" else "SSL",
            price=float(avg_price),
            touches=len(cluster),
            last_ts=last_ts,
        ))
    return pools


def detect_sweeps(df: pd.DataFrame, pools: List[LiquidityPool]
                  ) -> List[LiquiditySweep]:
    sweeps: List[LiquiditySweep] = []
    h = df["high"].values
    l = df["low"].values
    c = df["close"].values
    idx = df.index
    for pool in pools:
        # Only look at bars after the last pool touch
        try:
            start = df.index.get_loc(pool.last_ts) + 1
        except KeyError:
            continue
        if not isinstance(start, int):
            continue
        for i in range(start, len(df)):
            if pool.direction == "BSL":
                # Wick above pool but close back below = sweep
                if h[i] > pool.price and c[i] < pool.price:
                    pool.swept = True
                    pool.sweep_ts = idx[i]
                    sweeps.append(LiquiditySweep("BSL_SWEEP", i, idx[i], float(h[i]), pool.price))
                    break
            else:
                if l[i] < pool.price and c[i] > pool.price:
                    pool.swept = True
                    pool.sweep_ts = idx[i]
                    sweeps.append(LiquiditySweep("SSL_SWEEP", i, idx[i], float(l[i]), pool.price))
                    break
    return sweeps


def premium_discount_zone(df: pd.DataFrame, lookback: int = 50) -> dict:
    """Split the most recent dealing range into premium/equilibrium/discount."""
    recent = df.tail(lookback)
    hi = float(recent["high"].max())
    lo = float(recent["low"].min())
    eq = (hi + lo) / 2.0
    last = float(df["close"].iloc[-1])
    if last >= eq + (hi - eq) * 0.5:
        zone = "PREMIUM_DEEP"
    elif last >= eq:
        zone = "PREMIUM"
    elif last >= eq - (eq - lo) * 0.5:
        zone = "DISCOUNT"
    else:
        zone = "DISCOUNT_DEEP"
    return {"range_high": hi, "range_low": lo, "equilibrium": eq,
            "last": last, "zone": zone}


def detect_inducement(swings: List[SwingPoint], lookback: int = 5
                      ) -> Optional[SwingPoint]:
    """Inducement = the most recent minor swing inside the leg that protects
    a deeper liquidity level. Returns the latest qualifying swing or None."""
    if len(swings) < 3:
        return None
    return swings[-2]  # naive: the swing just before the latest one
