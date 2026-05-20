"""
ICT Optimal Trade Entry (OTE) zones using Fibonacci retracement.

OTE is the 62%-79% retracement of the most recent impulsive leg.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from apex_fx_bot.smc.structure import SwingPoint


@dataclass
class OTEZone:
    direction: str  # "BULL" | "BEAR"
    leg_low: float
    leg_high: float
    fib_62: float
    fib_705: float  # ICT "sweet spot"
    fib_79: float
    invalid_at: float
    target_extension: float  # -0.27 / 1.27 extension


def build_ote(swings, direction: str) -> Optional[OTEZone]:
    """Build OTE from the last impulsive leg matching direction."""
    if len(swings) < 2:
        return None
    last_high = next((s for s in reversed(swings) if s.kind == "HIGH"), None)
    last_low = next((s for s in reversed(swings) if s.kind == "LOW"), None)
    if last_high is None or last_low is None:
        return None

    if direction == "BULL":
        # leg = low -> high; entry on pullback inside 62%-79%
        if last_low.idx > last_high.idx:
            return None
        rng = last_high.price - last_low.price
        if rng <= 0:
            return None
        return OTEZone(
            direction="BULL",
            leg_low=last_low.price, leg_high=last_high.price,
            fib_62=last_high.price - rng * 0.62,
            fib_705=last_high.price - rng * 0.705,
            fib_79=last_high.price - rng * 0.79,
            invalid_at=last_low.price,
            target_extension=last_high.price + rng * 0.27,
        )
    else:
        if last_high.idx > last_low.idx:
            return None
        rng = last_high.price - last_low.price
        if rng <= 0:
            return None
        return OTEZone(
            direction="BEAR",
            leg_low=last_low.price, leg_high=last_high.price,
            fib_62=last_low.price + rng * 0.62,
            fib_705=last_low.price + rng * 0.705,
            fib_79=last_low.price + rng * 0.79,
            invalid_at=last_high.price,
            target_extension=last_low.price - rng * 0.27,
        )


def price_in_ote(ote: OTEZone, price: float) -> bool:
    if ote.direction == "BULL":
        return ote.fib_79 <= price <= ote.fib_62
    return ote.fib_62 <= price <= ote.fib_79
