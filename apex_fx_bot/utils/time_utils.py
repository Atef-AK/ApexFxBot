"""
Time / session helpers. Sessions are defined in UTC.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timezone
from typing import List, Optional


@dataclass(frozen=True)
class Session:
    name: str
    start_utc: time
    end_utc: time

    def contains(self, t: time) -> bool:
        # Sessions never wrap across midnight in our definition.
        return self.start_utc <= t < self.end_utc


# Standard FX sessions (UTC; not DST-adjusted because FX servers run UTC).
SESSIONS: List[Session] = [
    Session("ASIA",              time(0, 0),  time(7, 0)),
    Session("LONDON",            time(7, 0),  time(12, 0)),
    Session("LONDON_NY_OVERLAP", time(12, 0), time(16, 0)),
    Session("NEW_YORK",          time(16, 0), time(21, 0)),
    Session("LATE_NY",           time(21, 0), time(23, 59, 59)),
]

# ICT kill zones (high probability windows, UTC).
KILL_ZONES: List[Session] = [
    Session("LONDON_OPEN_KZ", time(7, 0),  time(10, 0)),
    Session("NY_OPEN_KZ",     time(12, 0), time(15, 0)),
    Session("LONDON_CLOSE_KZ",time(15, 0), time(16, 0)),
    Session("ASIA_KZ",        time(0, 0),  time(4, 0)),
]


def utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def current_session(now: Optional[datetime] = None) -> str:
    now = now or utcnow()
    t = now.time()
    for s in SESSIONS:
        if s.contains(t):
            return s.name
    return "OFF_HOURS"


def current_kill_zone(now: Optional[datetime] = None) -> Optional[str]:
    now = now or utcnow()
    t = now.time()
    for kz in KILL_ZONES:
        if kz.contains(t):
            return kz.name
    return None


def in_kill_zone(now: Optional[datetime] = None) -> bool:
    return current_kill_zone(now) is not None


def is_weekend(now: Optional[datetime] = None) -> bool:
    now = now or utcnow()
    # FX closes ~Fri 21:00 UTC, opens ~Sun 21:00 UTC
    weekday = now.weekday()  # Mon=0 ... Sun=6
    if weekday == 5:  # Saturday
        return True
    if weekday == 4 and now.time() >= time(21, 0):  # Fri after close
        return True
    if weekday == 6 and now.time() < time(21, 0):  # Sun before open
        return True
    return False
