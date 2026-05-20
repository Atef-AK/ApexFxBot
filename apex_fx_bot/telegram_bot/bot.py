"""
Async Telegram client + command handlers.

Uses python-telegram-bot v21 (async) under the hood through its raw Bot API
client so we don't need a long-poll application; we just send messages and
optionally serve a small command set if a token is configured.
"""
from __future__ import annotations

import asyncio
from typing import Optional

from telegram import Bot, Update
from telegram.constants import ParseMode
from telegram.error import RetryAfter, TelegramError, TimedOut
from telegram.ext import (
    Application, CommandHandler, ContextTypes,
)

from apex_fx_bot.config.settings import settings
from apex_fx_bot.database import repository as repo
from apex_fx_bot.database.models import Signal
from apex_fx_bot.news_engine.morning_recap import build_morning_recap
from apex_fx_bot.telegram_bot.formatter import (
    format_alert, format_signal, format_trade_update,
)
from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


class TelegramService:
    def __init__(self) -> None:
        self.token = settings.TELEGRAM_BOT_TOKEN
        self.chat_id = settings.TELEGRAM_CHAT_ID
        self.admin_chat_id = settings.TELEGRAM_ADMIN_CHAT_ID
        self._bot: Optional[Bot] = None
        self._app: Optional[Application] = None
        self.enabled = bool(self.token and self.chat_id)
        if not self.enabled:
            log.warning("Telegram disabled: missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
        self._engine_ref = None  # set later for /pause /resume commands

    def attach_engine(self, engine) -> None:
        self._engine_ref = engine

    # ------------------------------------------------- Lifecycle
    async def start(self) -> None:
        if not self.enabled:
            return
        self._bot = Bot(token=self.token)
        me = await self._bot.get_me()
        log.info("Telegram bot connected as @%s", me.username)

        # Start command handler app (long-polling) for /commands
        self._app = (
            Application.builder()
            .token(self.token)
            .build()
        )
        self._app.add_handler(CommandHandler("start", self._cmd_start))
        self._app.add_handler(CommandHandler("status", self._cmd_status))
        self._app.add_handler(CommandHandler("recap", self._cmd_recap))
        self._app.add_handler(CommandHandler("pause", self._cmd_pause))
        self._app.add_handler(CommandHandler("resume", self._cmd_resume))
        self._app.add_handler(CommandHandler("active", self._cmd_active))
        await self._app.initialize()
        await self._app.start()
        await self._app.updater.start_polling()
        log.info("Telegram polling started")

    async def stop(self) -> None:
        if self._app:
            try:
                await self._app.updater.stop()
            except Exception:  # noqa: BLE001
                pass
            await self._app.stop()
            await self._app.shutdown()

    # ------------------------------------------- Public publishers
    async def send_signal(self, sig: Signal) -> None:
        if not self.enabled:
            return
        text = format_signal(sig)
        msg = await self._send(self.chat_id, text)
        # Persist Telegram message id for future edits
        if msg is not None:
            try:
                from apex_fx_bot.database.session import get_session
                from sqlalchemy import update
                from apex_fx_bot.database.models import Signal as SigModel
                async with get_session() as s:
                    await s.execute(
                        update(SigModel)
                        .where(SigModel.id == sig.id)
                        .values(telegram_message_id=msg.message_id)
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not persist Telegram message id: %s", exc)

    async def send_trade_update(self, sig: Signal, message: str) -> None:
        if not self.enabled:
            return
        await self._send(self.chat_id, format_trade_update(sig, message))

    async def send_alert(self, title: str, body: str, admin_only: bool = False) -> None:
        if not self.enabled:
            return
        target = self.admin_chat_id if (admin_only and self.admin_chat_id) else self.chat_id
        await self._send(target, format_alert(title, body))

    async def send_morning_recap(self, price_changes_24h: dict | None = None) -> None:
        if not self.enabled:
            return
        text = await build_morning_recap(price_changes_24h)
        await self._send(self.chat_id, text)

    # ------------------------------------------- Internal send
    async def _send(self, chat_id: str | int, text: str):
        if not self._bot:
            return None
        for attempt in range(4):
            try:
                return await self._bot.send_message(
                    chat_id=chat_id, text=text,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
            except RetryAfter as exc:
                await asyncio.sleep(exc.retry_after + 1)
            except TimedOut:
                await asyncio.sleep(2)
            except TelegramError as exc:
                log.warning("Telegram error: %s", exc)
                await asyncio.sleep(2 * (attempt + 1))
        log.error("Telegram send failed after retries")
        return None

    # --------------------------------------------- Commands
    def _is_admin(self, update: Update) -> bool:
        if not self.admin_chat_id:
            return True
        return str(update.effective_chat.id) == str(self.admin_chat_id)

    async def _cmd_start(self, update: Update, _: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text(
            "<b>Apex FX Bot</b> online ✅\nCommands: /status /recap /pause /resume /active",
            parse_mode=ParseMode.HTML,
        )

    async def _cmd_status(self, update: Update, _: ContextTypes.DEFAULT_TYPE):
        active = await repo.get_active_signals()
        today = await repo.signals_today_count()
        paused = bool(getattr(self._engine_ref, "paused", False))
        await update.message.reply_text(
            f"<b>Status</b>\n"
            f"Engine: {'⏸ Paused' if paused else '▶️ Running'}\n"
            f"Active signals: <b>{len(active)}</b>\n"
            f"Signals today: <b>{today}</b>",
            parse_mode=ParseMode.HTML,
        )

    async def _cmd_recap(self, update: Update, _: ContextTypes.DEFAULT_TYPE):
        text = await build_morning_recap()
        await update.message.reply_text(text, parse_mode=ParseMode.HTML)

    async def _cmd_pause(self, update: Update, _: ContextTypes.DEFAULT_TYPE):
        if not self._is_admin(update):
            return
        if self._engine_ref:
            self._engine_ref.paused = True
        await update.message.reply_text("Engine paused ⏸")

    async def _cmd_resume(self, update: Update, _: ContextTypes.DEFAULT_TYPE):
        if not self._is_admin(update):
            return
        if self._engine_ref:
            self._engine_ref.paused = False
        await update.message.reply_text("Engine resumed ▶️")

    async def _cmd_active(self, update: Update, _: ContextTypes.DEFAULT_TYPE):
        active = await repo.get_active_signals()
        if not active:
            await update.message.reply_text("No active signals.")
            return
        lines = []
        for s in active:
            d = s.direction.value if hasattr(s.direction, "value") else s.direction
            lines.append(f"#{s.id} {s.symbol} {d} @ {s.entry} | SL {s.stop_loss} | TP {s.take_profit} | {s.status.value if hasattr(s.status, 'value') else s.status}")
        await update.message.reply_text("\n".join(lines))
