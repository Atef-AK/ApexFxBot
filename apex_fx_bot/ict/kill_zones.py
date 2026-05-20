"""
Convenience wrapper around utils.time_utils for ICT kill zone scoring.
"""
from __future__ import annotations

from apex_fx_bot.utils.time_utils import current_kill_zone, current_session


def kill_zone_score() -> int:
    """0-25 confluence score depending on the active kill zone / session."""
    kz = current_kill_zone()
    sess = current_session()
    if kz in ("LONDON_OPEN_KZ", "NY_OPEN_KZ"):
        return 25
    if kz == "LONDON_CLOSE_KZ":
        return 15
    if sess == "LONDON_NY_OVERLAP":
        return 20
    if sess in ("LONDON", "NEW_YORK"):
        return 12
    return 0
