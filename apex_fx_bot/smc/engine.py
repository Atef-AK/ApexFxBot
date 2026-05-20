"""
SMCEngine - composes structure + order blocks + FVGs + liquidity into a
single multi-timeframe assessment for one symbol.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pandas as pd

from apex_fx_bot.smc.fvg import FVG, active_fvgs, detect_fvgs, nearest_fvg
from apex_fx_bot.smc.liquidity import (
    LiquidityPool, LiquiditySweep, build_liquidity_pools, detect_inducement,
    detect_sweeps, premium_discount_zone,
)
from apex_fx_bot.smc.order_blocks import (
    OrderBlock, active_order_blocks, detect_order_blocks, nearest_unmitigated,
)
from apex_fx_bot.smc.structure import (
    StructureEvent, SwingPoint, Trend, current_trend, detect_structure_events,
    find_swings,
)


@dataclass
class TFAnalysis:
    timeframe: str
    trend: Trend
    swings: List[SwingPoint] = field(default_factory=list)
    events: List[StructureEvent] = field(default_factory=list)
    order_blocks: List[OrderBlock] = field(default_factory=list)
    fvgs: List[FVG] = field(default_factory=list)
    pools: List[LiquidityPool] = field(default_factory=list)
    sweeps: List[LiquiditySweep] = field(default_factory=list)
    pd_zone: dict = field(default_factory=dict)
    inducement: Optional[SwingPoint] = None
    last_close: float = 0.0


@dataclass
class SymbolAnalysis:
    symbol: str
    tfs: Dict[str, TFAnalysis] = field(default_factory=dict)

    def get(self, tf: str) -> Optional[TFAnalysis]:
        return self.tfs.get(tf)


def analyze_timeframe(df: pd.DataFrame, timeframe: str,
                      swing_lookback: int = 3) -> TFAnalysis:
    swings = find_swings(df, lookback=swing_lookback)
    events = detect_structure_events(df, swings)
    trend = current_trend(events)
    obs = detect_order_blocks(df, events)
    fvgs = detect_fvgs(df)
    pools = build_liquidity_pools(swings)
    sweeps = detect_sweeps(df, pools)
    pd_zone = premium_discount_zone(df)
    induce = detect_inducement(swings)
    return TFAnalysis(
        timeframe=timeframe,
        trend=trend,
        swings=swings[-30:],
        events=events[-20:],
        order_blocks=active_order_blocks(obs)[-20:],
        fvgs=active_fvgs(fvgs)[-20:],
        pools=pools[-20:],
        sweeps=sweeps[-20:],
        pd_zone=pd_zone,
        inducement=induce,
        last_close=float(df["close"].iloc[-1]),
    )


def analyze_symbol(candles_by_tf: Dict[str, pd.DataFrame],
                   symbol: str) -> SymbolAnalysis:
    sa = SymbolAnalysis(symbol=symbol)
    for tf, df in candles_by_tf.items():
        if df is None or len(df) < 50:
            continue
        sa.tfs[tf] = analyze_timeframe(df, tf)
    return sa
