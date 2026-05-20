"""
Symbol metadata: pip size, contract size, quote currency, type.

These are the values used for lot/risk calculations. Override per-broker as
needed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class SymbolSpec:
    symbol: str
    base: str
    quote: str
    pip_size: float          # price move equal to 1 pip
    pip_value_per_lot: float  # USD value of 1 pip on a 1.0 standard lot
    contract_size: float      # units per 1 standard lot
    type: str                 # "forex" | "metal" | "index"
    digits: int


# Conservative defaults aligned with most MT4/MT5 brokers.
SYMBOLS: Dict[str, SymbolSpec] = {
    "EURUSD": SymbolSpec("EURUSD", "EUR", "USD", 0.0001, 10.0, 100_000, "forex", 5),
    "GBPUSD": SymbolSpec("GBPUSD", "GBP", "USD", 0.0001, 10.0, 100_000, "forex", 5),
    "AUDUSD": SymbolSpec("AUDUSD", "AUD", "USD", 0.0001, 10.0, 100_000, "forex", 5),
    "NZDUSD": SymbolSpec("NZDUSD", "NZD", "USD", 0.0001, 10.0, 100_000, "forex", 5),
    "USDCAD": SymbolSpec("USDCAD", "USD", "CAD", 0.0001,  7.3, 100_000, "forex", 5),
    "USDCHF": SymbolSpec("USDCHF", "USD", "CHF", 0.0001, 10.9, 100_000, "forex", 5),
    "USDJPY": SymbolSpec("USDJPY", "USD", "JPY", 0.01,    6.6, 100_000, "forex", 3),
    "GBPJPY": SymbolSpec("GBPJPY", "GBP", "JPY", 0.01,    6.6, 100_000, "forex", 3),
    "EURJPY": SymbolSpec("EURJPY", "EUR", "JPY", 0.01,    6.6, 100_000, "forex", 3),
    "XAUUSD": SymbolSpec("XAUUSD", "XAU", "USD", 0.10,   10.0,     100, "metal", 2),
    "US30":   SymbolSpec("US30",   "US30", "USD", 1.0,    1.0,       1, "index", 1),
    "NAS100": SymbolSpec("NAS100", "NDX",  "USD", 1.0,    1.0,       1, "index", 1),
    "SPX500": SymbolSpec("SPX500", "SPX",  "USD", 0.1,    1.0,       1, "index", 1),
}


def get_spec(symbol: str) -> SymbolSpec:
    s = symbol.upper().replace("/", "")
    if s not in SYMBOLS:
        # Reasonable fallback for unknown 6-char FX pairs.
        if len(s) == 6 and s.endswith("JPY"):
            return SymbolSpec(s, s[:3], s[3:], 0.01, 6.6, 100_000, "forex", 3)
        if len(s) == 6:
            return SymbolSpec(s, s[:3], s[3:], 0.0001, 10.0, 100_000, "forex", 5)
        raise KeyError(f"Unknown symbol spec: {symbol}")
    return SYMBOLS[s]


def pips_between(symbol: str, price_a: float, price_b: float) -> float:
    spec = get_spec(symbol)
    return abs(price_a - price_b) / spec.pip_size
