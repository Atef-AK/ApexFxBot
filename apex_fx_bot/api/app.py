"""
FastAPI app - health checks, runtime control, and read-only stats.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import JSONResponse

from apex_fx_bot.config.settings import settings
from apex_fx_bot.database import repository as repo
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)

# Filled by main() at startup so endpoints can introspect state
_state: dict = {
    "feed": None,
    "engine": None,
    "trade_mgr": None,
    "telegram": None,
    "started_at": None,
}


def set_runtime(*, feed, engine, trade_mgr, telegram) -> None:
    _state["feed"] = feed
    _state["engine"] = engine
    _state["trade_mgr"] = trade_mgr
    _state["telegram"] = telegram
    _state["started_at"] = datetime.now(timezone.utc)


app = FastAPI(title="Apex FX Bot API", version="1.0.0", docs_url="/docs")


def require_api_key(authorization: Optional[str] = Header(None)) -> None:
    if not settings.API_KEY:
        return  # no key set = open in dev
    if authorization != f"Bearer {settings.API_KEY}":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")


@app.get("/")
async def root():
    return {"name": "apex-fx-bot", "status": "ok", "env": settings.ENV}


@app.get("/health")
async def health():
    feed = _state["feed"]
    engine = _state["engine"]
    now = datetime.now(timezone.utc)
    feed_ok = True
    stale_symbols = []
    if feed:
        for sym, st in feed.states.items():
            if st.is_stale(settings.STALE_DATA_THRESHOLD_SECONDS):
                stale_symbols.append(sym)
                feed_ok = False
    engine_ok = bool(engine and engine.last_loop_at
                     and (now - engine.last_loop_at).total_seconds() < 120)
    healthy = feed_ok and engine_ok
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "healthy": healthy,
            "feed_ok": feed_ok,
            "engine_ok": engine_ok,
            "stale_symbols": stale_symbols,
            "engine_paused": bool(engine and engine.paused),
            "uptime_seconds": (now - _state["started_at"]).total_seconds()
                if _state["started_at"] else 0,
        },
    )


@app.get("/signals/active")
async def active_signals(_: None = Depends(require_api_key)):
    active = await repo.get_active_signals()
    return [
        {
            "id": s.id, "symbol": s.symbol,
            "direction": s.direction.value if hasattr(s.direction, "value") else s.direction,
            "entry": s.entry, "stop_loss": s.stop_loss, "take_profit": s.take_profit,
            "lot_size": s.lot_size, "rr_ratio": s.rr_ratio,
            "confidence": s.confidence,
            "status": s.status.value if hasattr(s.status, "value") else s.status,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        }
        for s in active
    ]


@app.post("/engine/pause")
async def pause(_: None = Depends(require_api_key)):
    eng = _state["engine"]
    if not eng:
        raise HTTPException(503, "Engine not running")
    eng.paused = True
    return {"paused": True}


@app.post("/engine/resume")
async def resume(_: None = Depends(require_api_key)):
    eng = _state["engine"]
    if not eng:
        raise HTTPException(503, "Engine not running")
    eng.paused = False
    return {"paused": False}


@app.get("/news/today")
async def news_today(_: None = Depends(require_api_key)):
    events = await repo.todays_news()
    return [
        {"ts": e.ts.isoformat(), "currency": e.currency,
         "event": e.event, "impact": e.impact}
        for e in events
    ]
