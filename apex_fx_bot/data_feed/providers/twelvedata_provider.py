"""
Twelve Data provider.

REST for historical OHLC, WebSocket for live price stream.
Free tier supports forex + indices + commodities with reasonable rate limits.

Docs: https://twelvedata.com/docs
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import AsyncIterator, List, Optional

import httpx
import pandas as pd
import websockets

from apex_fx_bot.config.settings import settings
from apex_fx_bot.data_feed.base import MarketDataProvider, Tick
from apex_fx_bot.utils.logging_config import get_logger
from apex_fx_bot.utils.retry import async_retry

log = get_logger(__name__)

BASE_URL = "https://api.twelvedata.com"
WS_URL = "wss://ws.twelvedata.com/v1/quotes/price"

# Map our timeframe codes to Twelve Data's expected values
_TF_MAP = {
    "1M": "1min", "5M": "5min", "15M": "15min", "30M": "30min",
    "1H": "1h", "4H": "4h", "1D": "1day",
}

# Twelve Data uses slash-separated FX symbols
_SYMBOL_MAP = {
    "EURUSD": "EUR/USD", "GBPUSD": "GBP/USD", "USDJPY": "USD/JPY",
    "GBPJPY": "GBP/JPY", "EURJPY": "EUR/JPY", "AUDUSD": "AUD/USD",
    "NZDUSD": "NZD/USD", "USDCAD": "USD/CAD", "USDCHF": "USD/CHF",
    "XAUUSD": "XAU/USD",
    "US30": "DJI", "NAS100": "IXIC", "SPX500": "SPX",
}


def _td_symbol(sym: str) -> str:
    return _SYMBOL_MAP.get(sym.upper(), sym.upper())


class TwelveDataProvider(MarketDataProvider):
    name = "twelvedata"

    def __init__(self) -> None:
        self.api_key: Optional[str] = settings.TWELVEDATA_API_KEY
        self._http: Optional[httpx.AsyncClient] = None
        self._ws: Optional[websockets.WebSocketClientProtocol] = None
        self._connected = False

    async def connect(self) -> None:
        if not self.api_key:
            raise RuntimeError("TWELVEDATA_API_KEY missing")
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(15.0))
        self._connected = True
        log.info("TwelveDataProvider connected")

    async def disconnect(self) -> None:
        self._connected = False
        if self._http:
            await self._http.aclose()
        if self._ws:
            try:
                await self._ws.close()
            except Exception:  # noqa: BLE001
                pass

    @async_retry(exceptions=(httpx.HTTPError,), attempts=4, base_delay=2.0)
    async def get_historical(self, symbol: str, timeframe: str, limit: int = 500) -> pd.DataFrame:
        assert self._http is not None, "connect() first"
        interval = _TF_MAP.get(timeframe, "1h")
        params = {
            "symbol": _td_symbol(symbol),
            "interval": interval,
            "outputsize": min(limit, 5000),
            "apikey": self.api_key,
            "format": "JSON",
            "timezone": "UTC",
        }
        r = await self._http.get(f"{BASE_URL}/time_series", params=params)
        r.raise_for_status()
        payload = r.json()
        if "values" not in payload:
            raise RuntimeError(f"TwelveData error for {symbol} {timeframe}: {payload}")

        df = pd.DataFrame(payload["values"])
        df["datetime"] = pd.to_datetime(df["datetime"], utc=True)
        df = df.set_index("datetime").sort_index()
        # Ensure numeric and standardize columns
        for col in ("open", "high", "low", "close"):
            df[col] = pd.to_numeric(df[col], errors="coerce")
        if "volume" in df.columns:
            df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
        else:
            df["volume"] = 0.0
        df = df[["open", "high", "low", "close", "volume"]].dropna()
        return df

    async def stream_ticks(self, symbols: List[str]) -> AsyncIterator[Tick]:
        backoff = 1.0
        while self._connected:
            try:
                td_symbols = ",".join(_td_symbol(s) for s in symbols)
                url = f"{WS_URL}?apikey={self.api_key}"
                async with websockets.connect(url, ping_interval=20, ping_timeout=20) as ws:
                    self._ws = ws
                    # Subscribe
                    await ws.send(json.dumps({
                        "action": "subscribe",
                        "params": {"symbols": td_symbols},
                    }))
                    log.info("TwelveData WS subscribed to %d symbols", len(symbols))
                    backoff = 1.0  # reset
                    async for raw in ws:
                        msg = json.loads(raw)
                        if msg.get("event") != "price":
                            continue
                        sym = msg.get("symbol", "").replace("/", "")
                        price = float(msg.get("price", 0.0))
                        bid = float(msg.get("bid", price))
                        ask = float(msg.get("ask", price))
                        yield Tick(
                            symbol=sym,
                            ts=datetime.now(timezone.utc),
                            bid=bid, ask=ask, last=price,
                            volume=float(msg.get("day_volume", 0.0) or 0.0),
                        )
            except Exception as exc:  # noqa: BLE001
                log.warning("TwelveData WS lost: %s -> reconnect in %.1fs", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60.0)
