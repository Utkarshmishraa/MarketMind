"""The watch window, from the session owner (``shared.session``) and nothing else: a start anchor and an end anchor, on a
verified trading day. Defaults (the registry rows AIAD_CHANNEL_WINDOW_START / AIAD_CHANNEL_WINDOW_END): the cash open plus
5 minutes and the F&O close minus 15 minutes, which is 09:20 to 15:25 in the current era (the owner's request of 19 Nov 2026;
the options trade to the F&O close, the cash continuous session ends earlier). No clock time is written here: another era or
a special session moves the window by itself, and a day the calendar cannot verify has no window (fail closed).

Also: when the day's recorded bars are final (the owner's quiet rule), for the after-day step.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from typing import Any

from aiad.channel_watch.contracts import IST


class CalendarUnavailable(RuntimeError):
    """shared.session is not on this process's path (the ai image without core's session owner): no window, nothing runs."""


def start_anchor() -> str:
    """The window start as a session-owner anchor (AIAD_CHANNEL_WINDOW_START); a value that is not an anchor is ignored."""
    return _anchor("AIAD_CHANNEL_WINDOW_START", "CM_CAS.open+5m")


def end_anchor() -> str:
    """The window end as a session-owner anchor (AIAD_CHANNEL_WINDOW_END); a value that is not an anchor is ignored."""
    return _anchor("AIAD_CHANNEL_WINDOW_END", "FO.close-15m")


def _anchor(name: str, default: str) -> str:
    value = os.environ.get(name, "").strip()
    try:
        from shared import session
    except ImportError:
        return default
    return value if value and session.is_anchor(value) else default


class Clock:
    """The few questions the watch asks the session owner. ``module`` / ``schedule`` can be injected (tests, replay)."""

    def __init__(self, module: Any | None = None, schedule: Any | None = None) -> None:
        if module is None:
            try:
                from shared import session as module  # type: ignore[no-redef]
            except ImportError as exc:
                raise CalendarUnavailable("the trading calendar (shared.session) is not available to the AI service") from exc
        self.module = module
        self.schedule = schedule if schedule is not None else module.load()

    def window(self, day: date) -> tuple[datetime, datetime] | None:
        """[start, end) of the watch on ``day``: None on a day that is not a verified trading day."""
        if self.schedule.day_state(day) != self.module.OPEN:
            return None
        start = self.module.resolve_time(start_anchor(), day, self.schedule)
        end = self.module.resolve_time(end_anchor(), day, self.schedule)
        if start is None or end is None or end <= start:
            return None
        return self.schedule.at(day, start), self.schedule.at(day, end)

    def in_window(self, now: datetime) -> bool:
        """True inside today's window (IST)."""
        ist = now.astimezone(IST)
        w = self.window(ist.date())
        return w is not None and w[0] <= ist < w[1]

    def session_open(self, day: date, any_day: bool = False) -> datetime | None:
        """The cash open of ``day`` (IST), None when it is not a verified trading day (``any_day``: the era's open for a past date)."""
        return self.module.session_open_at(day, "CM_CAS", self.schedule, any_day=any_day)

    def bars_final(self, now: datetime) -> date | None:
        """The session whose recorded bars are final at ``now`` (the owner's quiet rule), else None."""
        final = self.module.bars_final_at(now, self.schedule)
        if final is None or now < final:
            return None
        since = self.module.quiet_since(now, self.schedule)
        return since.astimezone(IST).date() if since is not None else None

    def previous_day(self, day: date) -> date:
        """The trading session before ``day``."""
        return self.module.previous_session(day, schedule=self.schedule)

    def sessions_to(self, day: date, expiry: date) -> int | None:
        """Trading sessions from ``day`` to ``expiry`` (the owner's count), None when a day on the way is not verified."""
        try:
            return int(self.module.trading_sessions_to_expiry(day, expiry, self.schedule))
        except (ValueError, KeyError, TypeError):   # an unverifiable span is None, never a guess
            return None


def minutes_since_open(clock: Clock, at: datetime, any_day: bool = False) -> int | None:
    """Whole minutes from the cash open to ``at``; None when the day has no verified session."""
    opened = clock.session_open(at.astimezone(IST).date(), any_day)
    return None if opened is None else int((at.astimezone(IST) - opened) / timedelta(minutes=1))
