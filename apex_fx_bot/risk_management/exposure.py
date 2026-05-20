"""
Aggregate exposure / open-signals limits.
"""
from __future__ import annotations

from apex_fx_bot.config.settings import settings
from apex_fx_bot.database import repository as repo


async def can_open_new_signal() -> tuple[bool, str]:
    active = await repo.get_active_signals()
    if len(active) >= settings.MAX_OPEN_SIGNALS:
        return False, f"Max open signals reached ({settings.MAX_OPEN_SIGNALS})"
    if await repo.signals_today_count() >= settings.DAILY_MAX_SIGNALS:
        return False, f"Daily signal cap reached ({settings.DAILY_MAX_SIGNALS})"
    return True, ""
