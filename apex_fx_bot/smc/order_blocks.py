"""
Order blocks, mitigation blocks, breaker blocks.

Definitions used:
  - Bullish OB: the last down-close candle before a strong up move that
    breaks structure to the upside (BOS_UP).
  - Bearish OB: the last up-close candle before a strong down move that
    breaks structure to the downside (BOS_DOWN).
  - Mitigation block: an OB that has been revisited (wick into zone) but
    not yet broken.
  - Breaker: an OB whose origin swing has been violated, flipping polarity.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import pandas as pd

from apex_fx_bot.smc.structure import StructureEvent, SwingPoint


@dataclass
class OrderBlock:
    direction: str          # "BULL" | "BEAR"
    top: float
    bottom: float
    origin_idx: int
    origin_ts: pd.Timestamp
    kind: str = "OB"        # OB | MITIGATION | BREAKER
    mitigated: bool = False
    broken: bool = False
    tested_count: int = 0
    confluences: List[str] = field(default_factory=list)


def detect_order_blocks(df: pd.DataFrame, events: List[StructureEvent],
                        max_lookback: int = 25) -> List[OrderBlock]:
    obs: List[OrderBlock] = []
    if not events:
        return obs
    o = df["open"].values
    c = df["close"].values
    h = df["high"].values
    l = df["low"].values
    idx = df.index

    for ev in events:
        if ev.kind not in ("BOS_UP", "BOS_DOWN"):
            continue
        # search backwards for the last opposing-color candle before the move
        lookback_start = max(0, ev.idx - max_lookback)
        if ev.kind == "BOS_UP":
            for j in range(ev.idx - 1, lookback_start - 1, -1):
                if c[j] < o[j]:  # bearish candle
                    obs.append(OrderBlock(
                        direction="BULL",
                        top=float(max(o[j], c[j])),
                        bottom=float(l[j]),
                        origin_idx=j,
                        origin_ts=idx[j],
                    ))
                    break
        else:  # BOS_DOWN
            for j in range(ev.idx - 1, lookback_start - 1, -1):
                if c[j] > o[j]:  # bullish candle
                    obs.append(OrderBlock(
                        direction="BEAR",
                        top=float(h[j]),
                        bottom=float(min(o[j], c[j])),
                        origin_idx=j,
                        origin_ts=idx[j],
                    ))
                    break

    # Update mitigation / broken state using bars after origin
    for ob in obs:
        for k in range(ob.origin_idx + 1, len(df)):
            hi, lo, close = h[k], l[k], c[k]
            if ob.direction == "BULL":
                # mitigation: wick into zone
                if lo <= ob.top and hi >= ob.bottom:
                    ob.mitigated = True
                    ob.tested_count += 1
                # broken: close below bottom
                if close < ob.bottom:
                    ob.broken = True
                    ob.kind = "BREAKER"
                    break
            else:
                if hi >= ob.bottom and lo <= ob.top:
                    ob.mitigated = True
                    ob.tested_count += 1
                if close > ob.top:
                    ob.broken = True
                    ob.kind = "BREAKER"
                    break
        if ob.mitigated and not ob.broken and ob.kind == "OB":
            ob.kind = "MITIGATION"
    return obs


def active_order_blocks(obs: List[OrderBlock]) -> List[OrderBlock]:
    return [o for o in obs if not o.broken]


def nearest_unmitigated(obs: List[OrderBlock], price: float, direction: str
                        ) -> Optional[OrderBlock]:
    candidates = [o for o in obs if o.direction == direction
                  and not o.broken and not o.mitigated]
    if not candidates:
        return None
    if direction == "BULL":
        candidates = [o for o in candidates if o.top <= price]
        return max(candidates, key=lambda o: o.top) if candidates else None
    else:
        candidates = [o for o in candidates if o.bottom >= price]
        return min(candidates, key=lambda o: o.bottom) if candidates else None
