"""
Pure-numpy/pandas implementations of the technical indicators we need.

We avoid TA-Lib as a hard dependency (ships as a binary that's painful to install)
but the API mirrors what TA-Lib offers. If TA-Lib is available on the host,
swap these implementations - calling code only depends on the signature.
"""
from __future__ import annotations

from typing import Tuple

import numpy as np
import pandas as pd


# -------------------------------------------------------------- Moving averages
def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period, min_periods=period).mean()


# ----------------------------------------------------------------------- RSI
def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    up = delta.clip(lower=0)
    down = -delta.clip(upper=0)
    roll_up = up.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    roll_dn = down.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = roll_up / roll_dn.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


# ----------------------------------------------------------------------- MACD
def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
         ) -> Tuple[pd.Series, pd.Series, pd.Series]:
    fast_ema = ema(close, fast)
    slow_ema = ema(close, slow)
    line = fast_ema - slow_ema
    sig = ema(line, signal)
    hist = line - sig
    return line, sig, hist


# -------------------------------------------------------------------- ATR / TR
def true_range(df: pd.DataFrame) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    prev_c = c.shift(1)
    tr = pd.concat([
        (h - l),
        (h - prev_c).abs(),
        (l - prev_c).abs(),
    ], axis=1).max(axis=1)
    return tr


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    tr = true_range(df)
    return tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


# -------------------------------------------------------------------- ADX
def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    up = h.diff()
    dn = -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = true_range(df)
    atr_ = tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    plus_di = 100 * (pd.Series(plus_dm, index=df.index)
                     .ewm(alpha=1 / period, adjust=False, min_periods=period).mean() / atr_)
    minus_di = 100 * (pd.Series(minus_dm, index=df.index)
                      .ewm(alpha=1 / period, adjust=False, min_periods=period).mean() / atr_)
    dx = (100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan))
    return dx.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


# --------------------------------------------------------------- Bollinger
def bollinger(close: pd.Series, period: int = 20, k: float = 2.0
              ) -> Tuple[pd.Series, pd.Series, pd.Series]:
    mid = sma(close, period)
    std = close.rolling(window=period, min_periods=period).std(ddof=0)
    upper = mid + k * std
    lower = mid - k * std
    return upper, mid, lower


# ----------------------------------------------------------------- Stochastic
def stochastic(df: pd.DataFrame, k_period: int = 14, d_period: int = 3
               ) -> Tuple[pd.Series, pd.Series]:
    low_min = df["low"].rolling(k_period, min_periods=k_period).min()
    high_max = df["high"].rolling(k_period, min_periods=k_period).max()
    k = 100 * (df["close"] - low_min) / (high_max - low_min).replace(0, np.nan)
    d = k.rolling(d_period, min_periods=d_period).mean()
    return k, d


def stoch_rsi(close: pd.Series, period: int = 14, k_period: int = 3, d_period: int = 3
              ) -> Tuple[pd.Series, pd.Series]:
    r = rsi(close, period)
    low_min = r.rolling(period, min_periods=period).min()
    high_max = r.rolling(period, min_periods=period).max()
    sr = 100 * (r - low_min) / (high_max - low_min).replace(0, np.nan)
    k = sr.rolling(k_period, min_periods=k_period).mean()
    d = k.rolling(d_period, min_periods=d_period).mean()
    return k, d


# ----------------------------------------------------------------------- VWAP
def vwap(df: pd.DataFrame) -> pd.Series:
    """Anchored to start of session (resets daily, UTC)."""
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    vol = df["volume"].replace(0, 1.0)  # avoid divide-by-zero on FX without volume
    pv = tp * vol
    grp = df.index.floor("D")
    cum_pv = pv.groupby(grp).cumsum()
    cum_v = vol.groupby(grp).cumsum()
    return cum_pv / cum_v


def anchored_vwap(df: pd.DataFrame, anchor_ts: pd.Timestamp) -> pd.Series:
    sub = df[df.index >= anchor_ts]
    tp = (sub["high"] + sub["low"] + sub["close"]) / 3.0
    vol = sub["volume"].replace(0, 1.0)
    return (tp * vol).cumsum() / vol.cumsum()


# ----------------------------------------------------------------------- OBV
def obv(df: pd.DataFrame) -> pd.Series:
    direction = np.sign(df["close"].diff().fillna(0))
    return (direction * df["volume"]).cumsum()


# ------------------------------------------------------------------ Momentum
def momentum(close: pd.Series, period: int = 10) -> pd.Series:
    return close - close.shift(period)


# ------------------------------------------------------------ Volatility flag
def volatility_regime(df: pd.DataFrame, period: int = 14, lookback: int = 100) -> str:
    a = atr(df, period)
    cur = a.iloc[-1]
    med = a.tail(lookback).median()
    if pd.isna(cur) or pd.isna(med):
        return "UNKNOWN"
    ratio = cur / med
    if ratio > 1.5:
        return "HIGH"
    if ratio < 0.7:
        return "LOW"
    return "NORMAL"


# -------------------------------------------------- Aggregated indicator pack
def compute_indicator_pack(df: pd.DataFrame) -> pd.DataFrame:
    """Add all indicators to the dataframe (returns a copy)."""
    out = df.copy()
    out["ema20"] = ema(out["close"], 20)
    out["ema50"] = ema(out["close"], 50)
    out["ema200"] = ema(out["close"], 200)
    out["rsi14"] = rsi(out["close"], 14)
    line, sig, hist = macd(out["close"])
    out["macd"], out["macd_signal"], out["macd_hist"] = line, sig, hist
    out["atr14"] = atr(out, 14)
    out["adx14"] = adx(out, 14)
    up, mid, lo = bollinger(out["close"], 20, 2.0)
    out["bb_upper"], out["bb_mid"], out["bb_lower"] = up, mid, lo
    k, d = stochastic(out, 14, 3)
    out["stoch_k"], out["stoch_d"] = k, d
    sk, sd = stoch_rsi(out["close"])
    out["stochrsi_k"], out["stochrsi_d"] = sk, sd
    out["vwap"] = vwap(out)
    out["obv"] = obv(out)
    out["mom10"] = momentum(out["close"], 10)
    return out
