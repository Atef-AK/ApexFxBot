"""
Position sizing & risk calculations.

Hard rules (defaults overridable in settings):
  - MAX_RISK_USD: never lose more than this per trade
  - MIN_RR_RATIO: every signal must have at least this RR
  - lot_size rounded to the broker step (0.01 standard)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from apex_fx_bot.config.settings import settings
from apex_fx_bot.utils.logging_config import get_logger
from apex_fx_bot.utils.symbols import get_spec, pips_between

log = get_logger(__name__)


@dataclass
class PositionSize:
    lot_size: float
    risk_usd: float
    stop_pips: float
    rr_ratio: float
    margin_estimate_usd: float
    ok: bool
    reason: str = ""


def round_lot(lots: float, step: float = 0.01, min_lot: float = 0.01,
              max_lot: float = 50.0) -> float:
    if lots <= 0:
        return 0.0
    r = math.floor(lots / step) * step
    r = max(min_lot, min(r, max_lot))
    return round(r, 2)


def calc_position(symbol: str, entry: float, stop: float, target: float,
                  *, max_risk_usd: Optional[float] = None,
                  min_rr: Optional[float] = None) -> PositionSize:
    spec = get_spec(symbol)
    risk_cap = max_risk_usd if max_risk_usd is not None else settings.MAX_RISK_USD
    rr_min = min_rr if min_rr is not None else settings.MIN_RR_RATIO

    stop_pips = pips_between(symbol, entry, stop)
    reward_pips = pips_between(symbol, entry, target)

    if stop_pips < 1e-6:
        return PositionSize(0, 0, 0, 0, 0, False, "Stop distance too small")

    rr = reward_pips / stop_pips
    # Tolerate tiny float epsilon so a clean 1:2 setup isn't rejected
    if rr + 1e-6 < rr_min:
        return PositionSize(0, 0, stop_pips, rr, 0, False,
                            f"RR {rr:.2f} below min {rr_min}")

    # Pip value per 1.0 standard lot (USD).
    pip_value = spec.pip_value_per_lot
    if pip_value <= 0:
        return PositionSize(0, 0, stop_pips, rr, 0, False, "Pip value unknown")

    # Lots = risk / (pip_value * stop_pips)
    raw_lots = risk_cap / (pip_value * stop_pips)
    lots = round_lot(raw_lots)
    if lots <= 0:
        return PositionSize(0, 0, stop_pips, rr, 0, False,
                            "Computed size rounds to 0 lots")

    actual_risk = lots * pip_value * stop_pips
    # Margin estimate (1% guess for FX, 5% for indices, 2% for metals)
    margin_rate = 0.01 if spec.type == "forex" else 0.05 if spec.type == "index" else 0.02
    notional = lots * spec.contract_size * entry
    margin = notional * margin_rate

    return PositionSize(
        lot_size=lots,
        risk_usd=round(actual_risk, 2),
        stop_pips=round(stop_pips, 1),
        rr_ratio=round(rr, 2),
        margin_estimate_usd=round(margin, 2),
        ok=True,
    )
