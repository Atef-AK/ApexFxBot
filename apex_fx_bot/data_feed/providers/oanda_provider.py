"""
OANDA REST v20 provider.

Stable REST endpoints for OHLC and pricing stream (chunked HTTP, not raw WS).
Best for high-quality FX/metal/index data.

Docs: https://developer.oanda.com/rest-live-v20/introduction/
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import AsyncIterator, List, Optional

import httpx
import pandas as pd

from apex_fx_bot.config.settings import settings
from apex_fx_bot.data_feed.base import MarketDataProvider, Tick
from apex_fx_bot.utils.logging_config import get_logger
from apex_fx_bot.utils.retry import async_retry

log = get_logger(__name__)

_TF_MAP = {
    "1M": "M1", "5M": "M5", "15M": "M15", "30M": "M30",
    "1H": "H1", "4H": "H4", "1D": "D",
}

_SYMBOL_MAP = {
    "EURUSD": "EUR_USD", "GBPUSD": "GBP_USD", "USDJPY": "USD_JPY",
    "GBPJPY": "GBP_JPY", "EURJPY": "EUR_JPY", "AUDUSD": "AUD_USD",
    "NZDUSD": "NZD_USD", "USDCAD": "USD_CAD", "USDCHF": "USD_CHF",
    "XAUUSD": "XAU_USD",
    "US30": "US30_USD", "NAS100": "NAS100_USD", "SPX500": "SPX500_USD",
}


def _oanda_sym(s: str) -> str:
    return _SYMBOL_MAP.get(s.upper(), s.upper())


class OandaProvider(MarketDataProvider):
    name = "oanda"

    def __init__(self) -> None:
        self.api_key = settings.OANDA_API_KEY
        self.account = settings.OANDA_ACCOUNT_ID
        self.env = settings.OANDA_ENV
        self._http: Optional[httpx.AsyncClient] = None
        self._stream: Optional[httpx.AsyncClient] = None
        self._connected = False

    @property
    def base_rest(self) -> str:
        return ("https://api-fxpractice.oanda.com" if self.env == "practice"
                else "https://api-fxtrade.oanda.com")

    @property
    def base_stream(self) -> str:
        return ("https://stream-fxpractice.oanda.com" if self.env == "practice"
                else "https://stream-fxtrade.oanda.com")

    @property
    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"}

    async def connect(self) -> None:
        if not (self.api_key and self.account):
            raise RuntimeError("OANDA_API_KEY / OANDA_ACCOUNT_ID missing")
        self._http = httpx.AsyncClient(
            headers=self._headers, timeout=httpx.Timeout(20.0)
        )
        self._stream = httpx.AsyncClient(
            headers=self._headers, timeout=httpx.Timeout(None, read=None)
        )
        self._connected = True
        log.info("OandaProvider connected (%s)", self.env)

    async def disconnect(self) -> None:
        self._connected = False
        for c in (self._http, self._stream):
            if c:
                await c.aclose()

    @async_retry(exceptions=(httpx.HTTPError,), attempts=4, base_delay=2.0)
    async def get_historical(self, symbol: str, timeframe: str, limit: int = 500) -> pd.DataFrame:
        assert self._http is not None
        instrument = _oanda_sym(symbol)
        params = {"granularity": _TF_MAP.get(timeframe, "H1"),
                  "count": min(limit, 5000), "price": "M"}
        r = await self._http.get(f"{self.base_rest}/v3/instruments/{instrument}/candles",
                                 params=params)
        r.raise_for_status()
        data = r.json()
        rows = []
        for c in data.get("candles", []):
            if not c.get("complete", True):
                continue
            mid = c["mid"]
            rows.append({
                "ts": pd.to_datetime(c["time"], utc=True),
                "open": float(mid["o"]), "high": float(mid["h"]),
                "low": float(mid["l"]),  "close": float(mid["c"]),
                "volume": float(c.get("volume", 0)),
            })
        df = pd.DataFrame(rows).set_index("ts").sort_index()
        return df

    async def stream_ticks(self, symbols: List[str]) -> AsyncIterator[Tick]:
        assert self._stream is not None
        backoff = 1.0
        while self._connected:
            try:
                instruments = ",".join(_oanda_sym(s) for s in symbols)
                url = (f"{self.base_stream}/v3/accounts/{self.account}"
                       f"/pricing/stream?instruments={instruments}")
                async with self._stream.stream("GET", url) as resp:
                    resp.raise_for_status()
                    log.info("OANDA pricing stream open (%d instruments)", len(symbols))
                    backoff = 1.0
                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        try:
                            msg = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if msg.get("type") != "PRICE":
                            continue
                        sym = msg["instrument"].replace("_", "")
                        bids = msg.get("bids") or [{"price": "0"}]
                        asks = msg.get("asks") or [{"price": "0"}]
                        bid = float(bids[0]["price"])
                        ask = float(asks[0]["price"])
                        yield Tick(
                            symbol=sym,
                            ts=datetime.now(timezone.utc),
                            bid=bid, ask=ask, last=(bid + ask) / 2,
                            volume=0.0,
                        )
            except Exception as exc:  # noqa: BLE001
                log.warning("OANDA stream lost: %s -> reconnect in %.1fs", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60.0)
