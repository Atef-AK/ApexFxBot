"""
Orchestrator - wires together every service and runs the bot lifecycle.

Run order:
  1. setup logging + init DB schema
  2. start DataFeedManager
  3. start Telegram service
  4. seed calendar
  5. start SignalEngine + TradeManager
  6. start Watchdog + Scheduler
  7. start FastAPI (via uvicorn task) - optional
  8. wait for shutdown signal
"""
from __future__ import annotations

import asyncio
import signal
from typing import Optional

import uvicorn

from apex_fx_bot.api.app import app as fastapi_app, set_runtime
from apex_fx_bot.config.settings import settings
from apex_fx_bot.core.scheduler import Scheduler
from apex_fx_bot.core.watchdog import Watchdog
from apex_fx_bot.data_feed.factory import build_provider
from apex_fx_bot.data_feed.manager import DataFeedManager
from apex_fx_bot.database.session import dispose_db, init_db
from apex_fx_bot.news_engine.calendar import refresh_calendar
from apex_fx_bot.signal_engine.engine import SignalEngine
from apex_fx_bot.signal_engine.trade_manager import TradeManager
from apex_fx_bot.telegram_bot.bot import TelegramService
from apex_fx_bot.utils.logging_config import get_logger, setup_logging

log = get_logger(__name__)


class Orchestrator:
    def __init__(self) -> None:
        self.feed: Optional[DataFeedManager] = None
        self.engine: Optional[SignalEngine] = None
        self.trade_mgr: Optional[TradeManager] = None
        self.telegram: Optional[TelegramService] = None
        self.watchdog: Optional[Watchdog] = None
        self.scheduler: Optional[Scheduler] = None
        self._uvicorn_task: Optional[asyncio.Task] = None
        self._shutdown = asyncio.Event()

    async def start(self) -> None:
        setup_logging()
        log.info("════════════════════════════════════════")
        log.info("  Apex FX Bot starting (env=%s)", settings.ENV)
        log.info("  Symbols=%s | TFs=%s | provider=%s",
                 settings.SYMBOLS, settings.TIMEFRAMES, settings.MARKET_DATA_PROVIDER)
        log.info("════════════════════════════════════════")

        # 1) DB schema (safety net; Alembic recommended in prod)
        await init_db()

        # 2) Telegram (so we can broadcast subsequent errors)
        self.telegram = TelegramService()
        await self.telegram.start()

        # 3) Data feed
        provider = build_provider()
        self.feed = DataFeedManager(provider, settings.SYMBOLS, settings.TIMEFRAMES)
        await self.feed.start()

        # 4) Calendar seed (non-blocking failure)
        try:
            await refresh_calendar(days=2)
        except Exception as exc:  # noqa: BLE001
            log.warning("Initial calendar refresh failed: %s", exc)

        # 5) Engines
        self.engine = SignalEngine(self.feed, publisher=self._publish_signal)
        self.telegram.attach_engine(self.engine)
        await self.engine.start()

        self.trade_mgr = TradeManager(self.feed, publisher=self._publish_trade_update)
        await self.trade_mgr.start()

        # 6) Watchdog + Scheduler
        self.watchdog = Watchdog(self.feed, self.engine, self.telegram)
        await self.watchdog.start()
        self.scheduler = Scheduler(telegram=self.telegram, feed=self.feed)
        self.scheduler.start()

        # 7) FastAPI in-process
        set_runtime(feed=self.feed, engine=self.engine,
                    trade_mgr=self.trade_mgr, telegram=self.telegram)
        self._uvicorn_task = asyncio.create_task(self._run_uvicorn(), name="uvicorn")

        # 8) Notify
        if self.telegram.enabled:
            await self.telegram.send_alert(
                "Apex FX Bot online",
                f"Provider: <code>{settings.MARKET_DATA_PROVIDER}</code>\n"
                f"Symbols: <code>{', '.join(settings.SYMBOLS)}</code>\n"
                f"Min confidence: <code>{settings.MIN_CONFIDENCE}</code>\n"
                f"Max risk/trade: <code>${settings.MAX_RISK_USD}</code>",
                admin_only=True,
            )

        log.info("All services started.")

    async def _run_uvicorn(self) -> None:
        config = uvicorn.Config(
            fastapi_app,
            host=settings.API_HOST, port=settings.API_PORT,
            log_level="warning", lifespan="on",
        )
        server = uvicorn.Server(config)
        await server.serve()

    async def _publish_signal(self, sig) -> None:
        if self.telegram and self.telegram.enabled:
            await self.telegram.send_signal(sig)

    async def _publish_trade_update(self, sig, msg) -> None:
        if self.telegram and self.telegram.enabled:
            await self.telegram.send_trade_update(sig, msg)

    async def shutdown(self) -> None:
        log.info("Shutting down...")
        for svc in (self.watchdog, self.engine, self.trade_mgr, self.feed, self.telegram):
            if svc:
                try:
                    await svc.stop()
                except Exception as exc:  # noqa: BLE001
                    log.warning("Error stopping %s: %s", svc.__class__.__name__, exc)
        if self.scheduler:
            self.scheduler.shutdown()
        if self._uvicorn_task:
            self._uvicorn_task.cancel()
            await asyncio.gather(self._uvicorn_task, return_exceptions=True)
        await dispose_db()
        log.info("Bye.")

    async def run_forever(self) -> None:
        loop = asyncio.get_running_loop()
        for sig_name in ("SIGINT", "SIGTERM"):
            try:
                loop.add_signal_handler(getattr(signal, sig_name),
                                        self._shutdown.set)
            except NotImplementedError:
                # Windows
                pass
        await self.start()
        await self._shutdown.wait()
        await self.shutdown()
