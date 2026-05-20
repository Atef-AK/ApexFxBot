"""
Apex FX Bot - entry point.

Usage:
    python -m apex_fx_bot                 # run the live bot
    python -m apex_fx_bot --recap         # send today's macro recap and exit
    python -m apex_fx_bot --backtest XAUUSD --bars 5000  # offline backtest
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from apex_fx_bot.config.settings import settings
from apex_fx_bot.core.orchestrator import Orchestrator
from apex_fx_bot.utils.logging_config import setup_logging, get_logger


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Apex FX Bot")
    p.add_argument("--recap", action="store_true", help="Send morning recap to Telegram and exit")
    p.add_argument("--backtest", metavar="SYMBOL", help="Run backtest on a symbol")
    p.add_argument("--bars", type=int, default=5000, help="Backtest bars (1m base)")
    return p.parse_args()


async def _run_live() -> int:
    orch = Orchestrator()
    await orch.run_forever()
    return 0


async def _run_recap() -> int:
    from apex_fx_bot.database.session import init_db, dispose_db
    from apex_fx_bot.news_engine.calendar import refresh_calendar
    from apex_fx_bot.telegram_bot.bot import TelegramService
    await init_db()
    try:
        await refresh_calendar(days=1)
        tg = TelegramService()
        await tg.start()
        await tg.send_morning_recap()
        await tg.stop()
    finally:
        await dispose_db()
    return 0


async def _run_backtest(symbol: str, bars: int) -> int:
    """Offline backtest using the mock provider with deterministic data."""
    from apex_fx_bot.data_feed.providers.mock_provider import MockProvider
    from apex_fx_bot.backtesting.engine import run_backtest

    log = get_logger("backtest")
    p = MockProvider()
    await p.connect()
    log.info("Fetching %d 1m bars for %s ...", bars, symbol)
    df = await p.get_historical(symbol, "1M", limit=bars)
    log.info("Running backtest ...")
    rep = run_backtest(symbol, df)
    print("\n=== BACKTEST RESULT ===")
    print(f"Symbol:         {symbol}")
    print(f"Trades:         {rep.total}")
    print(f"Wins:           {rep.wins}")
    print(f"Losses:         {rep.losses}")
    print(f"Breakevens:     {rep.breakevens}")
    print(f"Win rate:       {rep.win_rate*100:.2f}%")
    print(f"Total R:        {rep.total_r:+.2f}")
    print(f"Expectancy:     {rep.expectancy_r:+.3f} R/trade")
    print(f"Max drawdown:   -{rep.max_drawdown_r:.2f} R")
    return 0


def main() -> int:
    setup_logging()
    args = _parse_args()
    if args.recap:
        return asyncio.run(_run_recap())
    if args.backtest:
        return asyncio.run(_run_backtest(args.backtest, args.bars))
    return asyncio.run(_run_live())


if __name__ == "__main__":
    sys.exit(main())
