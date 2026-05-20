"""
Backtesting engine - historical bar replay over the same signal pipeline.

For each step:
  1. Slice candles up to time `t` for all TFs
  2. Run analyze_symbol + build_confluence + enrich_with_indicators
  3. If a signal is emitted, simulate entry/SL/TP using subsequent bars
  4. Aggregate stats: win rate, expectancy, drawdown, R-sum
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List

import numpy as np
import pandas as pd

from apex_fx_bot.config.settings import settings
from apex_fx_bot.risk_management.sizing import calc_position
from apex_fx_bot.signal_engine.confluence import build_confluence, enrich_with_indicators
from apex_fx_bot.smc.engine import analyze_symbol


@dataclass
class BacktestTrade:
    symbol: str
    direction: str
    entry_ts: datetime
    entry: float
    stop: float
    target: float
    exit_ts: datetime | None = None
    exit_price: float | None = None
    result: str = "OPEN"  # WIN / LOSS / BE
    r_multiple: float = 0.0
    confidence: int = 0


@dataclass
class BacktestReport:
    trades: List[BacktestTrade] = field(default_factory=list)
    total: int = 0
    wins: int = 0
    losses: int = 0
    breakevens: int = 0
    win_rate: float = 0.0
    expectancy_r: float = 0.0
    total_r: float = 0.0
    max_drawdown_r: float = 0.0

    def finalize(self) -> "BacktestReport":
        self.total = len(self.trades)
        self.wins = sum(1 for t in self.trades if t.result == "WIN")
        self.losses = sum(1 for t in self.trades if t.result == "LOSS")
        self.breakevens = sum(1 for t in self.trades if t.result == "BE")
        if self.total:
            self.win_rate = round(self.wins / self.total, 4)
        rs = [t.r_multiple for t in self.trades]
        self.total_r = round(sum(rs), 2)
        if rs:
            self.expectancy_r = round(self.total_r / len(rs), 3)
        # drawdown on cumulative R curve
        if rs:
            equity = np.cumsum(rs)
            peak = np.maximum.accumulate(equity)
            dd = peak - equity
            self.max_drawdown_r = float(round(dd.max(), 2))
        return self


def resample_tf(df_1m: pd.DataFrame, tf: str) -> pd.DataFrame:
    rule_map = {"5M": "5min", "15M": "15min", "30M": "30min",
                "1H": "1h", "4H": "4h", "1D": "1D", "1M": "1min"}
    rule = rule_map.get(tf, "1h")
    o = df_1m["open"].resample(rule).first()
    h = df_1m["high"].resample(rule).max()
    l = df_1m["low"].resample(rule).min()
    c = df_1m["close"].resample(rule).last()
    v = df_1m["volume"].resample(rule).sum()
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": v}).dropna()


def simulate_outcome(df_after: pd.DataFrame, entry: float, stop: float,
                     target: float, direction: str, bars_to_test: int = 1000
                     ) -> tuple[str, float, datetime | None, float | None]:
    """Walk forward and return (result, r_multiple, exit_ts, exit_price)."""
    R = abs(entry - stop)
    for ts, row in df_after.head(bars_to_test).iterrows():
        hi, lo = row["high"], row["low"]
        if direction == "BUY":
            # SL check first (conservative)
            if lo <= stop:
                return "LOSS", -1.0, ts, stop
            if hi >= target:
                return "WIN", (target - entry) / R, ts, target
        else:
            if hi >= stop:
                return "LOSS", -1.0, ts, stop
            if lo <= target:
                return "WIN", (entry - target) / R, ts, target
    return "OPEN", 0.0, None, None


def run_backtest(symbol: str, df_1m: pd.DataFrame,
                 step_minutes: int = 15) -> BacktestReport:
    """Replay history at `step_minutes` cadence using 1m base data."""
    tfs = ["4H", "1H", "15M", "5M"]
    tf_dfs = {tf: resample_tf(df_1m, tf) for tf in tfs}

    report = BacktestReport()
    last_signal_idx = -10_000

    # Iterate at the 5M cadence
    step = "5min"
    timestamps = df_1m.resample(step).first().index
    for i, t in enumerate(timestamps):
        if i - last_signal_idx < 12:  # cooldown 1h
            continue
        # Build sliced dataframes up to t (inclusive)
        sliced = {}
        for tf in tfs:
            d = tf_dfs[tf]
            d = d[d.index <= t]
            if len(d) < 100:
                sliced = None
                break
            sliced[tf] = d.tail(settings.HISTORY_BARS)
        if not sliced:
            continue

        sa = analyze_symbol(sliced, symbol)
        rep = build_confluence(symbol, sa)
        if rep is None:
            continue
        rep = enrich_with_indicators(rep, sliced["5M"], sliced["15M"])
        if rep.score < settings.MIN_CONFIDENCE:
            continue

        ps = calc_position(symbol, rep.entry, rep.stop, rep.target)
        if not ps.ok:
            continue

        # Simulate outcome on subsequent 5M bars
        future = tf_dfs["5M"][tf_dfs["5M"].index > t]
        result, rmult, exit_ts, exit_price = simulate_outcome(
            future, rep.entry, rep.stop, rep.target, rep.direction
        )
        if result == "OPEN":
            continue
        report.trades.append(BacktestTrade(
            symbol=symbol, direction=rep.direction,
            entry_ts=t, entry=rep.entry, stop=rep.stop, target=rep.target,
            exit_ts=exit_ts, exit_price=exit_price,
            result=result, r_multiple=rmult, confidence=rep.score,
        ))
        last_signal_idx = i

    return report.finalize()
