"""
Confluence scorer.

A signal is assembled by stacking weighted confluences across multiple TFs.
Final confidence = sum(weights) clipped to 100. We require:
  - HTF (4H) bias aligned with intended direction
  - 1H structure agreeing
  - 15M setup (sweep / OB / FVG mitigation)
  - 5M entry trigger

Each module of the analysis (SMC, ICT, indicators, volume profile) contributes
points. The signal engine then picks the strongest setup per symbol.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pandas as pd

from apex_fx_bot.indicators.technical import compute_indicator_pack, volatility_regime
from apex_fx_bot.ict.kill_zones import kill_zone_score
from apex_fx_bot.ict.ote import build_ote, price_in_ote
from apex_fx_bot.smc.engine import SymbolAnalysis, TFAnalysis
from apex_fx_bot.smc.fvg import nearest_fvg
from apex_fx_bot.smc.order_blocks import nearest_unmitigated
from apex_fx_bot.smc.structure import Trend
from apex_fx_bot.volume_profile.profile import build_volume_profile, volume_imbalance


@dataclass
class Confluence:
    name: str
    weight: int
    detail: str


@dataclass
class ConfluenceReport:
    direction: str  # "BUY" | "SELL"
    score: int
    items: List[Confluence] = field(default_factory=list)
    htf_bias: Optional[Trend] = None
    setup_kind: str = ""  # e.g. "OB_MITIGATION", "FVG_BULL", "OTE_LONG"
    entry: Optional[float] = None
    stop: Optional[float] = None
    target: Optional[float] = None

    def add(self, name: str, weight: int, detail: str = "") -> None:
        self.items.append(Confluence(name, weight, detail))
        self.score = min(100, self.score + weight)

    def reason_text(self) -> str:
        return "\n".join(f"• {c.name} (+{c.weight}): {c.detail}" for c in self.items)


def _direction_from_trend(trend: Trend) -> Optional[str]:
    if trend == Trend.BULL:
        return "BUY"
    if trend == Trend.BEAR:
        return "SELL"
    return None


def build_confluence(symbol: str, sa: SymbolAnalysis) -> Optional[ConfluenceReport]:
    """Return the best confluence report for this symbol or None."""
    # We need at least the 4 standard TFs
    h4 = sa.get("4H")
    h1 = sa.get("1H")
    m15 = sa.get("15M")
    m5 = sa.get("5M")
    if not all([h4, h1, m15, m5]):
        return None

    bias_dir = _direction_from_trend(h4.trend)
    if bias_dir is None:
        return None
    # Require 1H alignment
    if h1.trend != h4.trend:
        return None

    rep = ConfluenceReport(direction=bias_dir, score=0, htf_bias=h4.trend)
    rep.add("4H Bias", 15, f"HTF trend = {h4.trend.value}")
    rep.add("1H Alignment", 10, f"1H trend = {h1.trend.value}")

    last_close = m5.last_close

    # ---- Liquidity sweep (15M) ----------------------------------------------
    if m15.sweeps:
        latest_sweep = m15.sweeps[-1]
        if (bias_dir == "BUY" and latest_sweep.direction == "SSL_SWEEP") or \
           (bias_dir == "SELL" and latest_sweep.direction == "BSL_SWEEP"):
            rep.add("Liquidity Sweep", 18,
                    f"{latest_sweep.direction} at {latest_sweep.price:.5f}")

    # ---- Premium/discount alignment ----------------------------------------
    pd_zone = m15.pd_zone or {}
    zone = pd_zone.get("zone", "")
    if bias_dir == "BUY" and zone.startswith("DISCOUNT"):
        rep.add("Discount Pricing", 10, f"M15 zone = {zone}")
    if bias_dir == "SELL" and zone.startswith("PREMIUM"):
        rep.add("Premium Pricing", 10, f"M15 zone = {zone}")

    # ---- Order block mitigation (entry candidate) --------------------------
    ob_dir = "BULL" if bias_dir == "BUY" else "BEAR"
    ob = nearest_unmitigated(m15.order_blocks, last_close, ob_dir)
    setup_entry = None
    setup_stop = None
    setup_kind = ""
    if ob:
        rep.add("Unmitigated Order Block (15M)", 15,
                f"{ob.direction} OB [{ob.bottom:.5f} - {ob.top:.5f}]")
        if bias_dir == "BUY":
            setup_entry = (ob.top + ob.bottom) / 2
            setup_stop = ob.bottom - (ob.top - ob.bottom) * 0.5
        else:
            setup_entry = (ob.top + ob.bottom) / 2
            setup_stop = ob.top + (ob.top - ob.bottom) * 0.5
        setup_kind = "OB_MITIGATION"

    # ---- FVG (15M) ----------------------------------------------------------
    fvg = nearest_fvg(m15.fvgs, last_close, ob_dir)
    if fvg:
        rep.add("Fair Value Gap (15M)", 10,
                f"{fvg.direction} FVG @ CE {fvg.ce:.5f}")
        if setup_entry is None:
            setup_entry = fvg.ce
            if bias_dir == "BUY":
                setup_stop = fvg.bottom - (fvg.top - fvg.bottom) * 0.5
            else:
                setup_stop = fvg.top + (fvg.top - fvg.bottom) * 0.5
            setup_kind = "FVG_MITIGATION"

    # ---- OTE (1H leg) -------------------------------------------------------
    ote = build_ote(h1.swings, ob_dir)
    if ote and price_in_ote(ote, last_close):
        rep.add("OTE 62-79% (1H)", 12, f"{ote.direction} OTE")
        if setup_entry is None:
            setup_entry = ote.fib_705
            setup_stop = ote.invalid_at
            setup_kind = "OTE"

    if setup_entry is None or setup_stop is None:
        return None

    # ---- Kill zone ----------------------------------------------------------
    kz = kill_zone_score()
    if kz:
        rep.add("Kill Zone / Session", kz, "Current session is high-probability")

    rep.setup_kind = setup_kind
    rep.entry = float(setup_entry)
    rep.stop = float(setup_stop)
    # Initial target: 2R; signal engine can extend using HTF objectives.
    risk = abs(setup_entry - setup_stop)
    rep.target = float(setup_entry + risk * 2.0) if bias_dir == "BUY" \
        else float(setup_entry - risk * 2.0)

    return rep


def enrich_with_indicators(rep: ConfluenceReport, df_5m: pd.DataFrame,
                           df_15m: pd.DataFrame) -> ConfluenceReport:
    """Apply indicator confluences on top of an SMC-based setup."""
    ind5 = compute_indicator_pack(df_5m)
    ind15 = compute_indicator_pack(df_15m)

    last5 = ind5.iloc[-1]
    last15 = ind15.iloc[-1]

    # EMA stack (5M)
    if rep.direction == "BUY" and last5["ema20"] > last5["ema50"] > last5["ema200"]:
        rep.add("EMA stack bullish (5M)", 6, "20>50>200")
    if rep.direction == "SELL" and last5["ema20"] < last5["ema50"] < last5["ema200"]:
        rep.add("EMA stack bearish (5M)", 6, "20<50<200")

    # MACD momentum (15M)
    if rep.direction == "BUY" and last15["macd_hist"] > 0:
        rep.add("MACD bullish (15M)", 4, f"hist={last15['macd_hist']:.5f}")
    if rep.direction == "SELL" and last15["macd_hist"] < 0:
        rep.add("MACD bearish (15M)", 4, f"hist={last15['macd_hist']:.5f}")

    # RSI alignment (5M) — not overbought/oversold against the trade
    if rep.direction == "BUY" and 35 < last5["rsi14"] < 70:
        rep.add("RSI healthy long zone (5M)", 4, f"rsi={last5['rsi14']:.1f}")
    if rep.direction == "SELL" and 30 < last5["rsi14"] < 65:
        rep.add("RSI healthy short zone (5M)", 4, f"rsi={last5['rsi14']:.1f}")

    # ADX strong-trend confirmation (15M)
    if last15["adx14"] >= 20:
        rep.add("ADX trending (15M)", 4, f"adx={last15['adx14']:.1f}")

    # Volatility regime filter
    regime = volatility_regime(df_15m)
    if regime == "HIGH":
        # high volatility reduces confidence (counter weight)
        rep.add("Volatility filter", -5, "regime=HIGH (caution)")
    elif regime == "NORMAL":
        rep.add("Volatility filter", 3, "regime=NORMAL")

    # Volume imbalance (15M)
    imb = volume_imbalance(df_15m, window=20)
    if rep.direction == "BUY" and imb > 0.1:
        rep.add("Volume delta bullish (15M)", 4, f"imb={imb:.2f}")
    if rep.direction == "SELL" and imb < -0.1:
        rep.add("Volume delta bearish (15M)", 4, f"imb={imb:.2f}")

    # Volume profile context (15M)
    vp = build_volume_profile(df_15m.tail(200))
    last = float(df_15m["close"].iloc[-1])
    if rep.direction == "BUY" and last <= vp.val:
        rep.add("Below Value Area (long)", 5, f"VAL={vp.val:.5f}")
    if rep.direction == "SELL" and last >= vp.vah:
        rep.add("Above Value Area (short)", 5, f"VAH={vp.vah:.5f}")

    rep.score = max(0, min(100, rep.score))
    return rep
