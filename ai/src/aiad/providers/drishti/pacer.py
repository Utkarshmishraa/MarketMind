"""Keeps Drishti requests inside the account's REST limits (T-4117): the Sandbox plan allows 10 requests a minute and
1,000 a day, one bucket for every REST product (read from the free `/v1/account/limits` on 19 Nov 2026; D2
https://drishti.manasija.in/docs/pricing lists the same per plan).

Before each request it waits (an injectable sleep, so tests never sleep) until one more fits in the last 60 seconds,
and refuses outright once the UTC day's count is used up. It counts only requests really sent: answers from the cache
never reach it. The day's count starts from the ledger, so a new run knows what earlier runs used.
"""
from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta

from aiad.providers.drishti import store

PER_MINUTE = 10
PER_DAY = 1000
WINDOW = timedelta(seconds=60)

Clock = Callable[[], datetime]


class DayFull(RuntimeError):
    """The day's request allowance is used up; the message says how many were sent and when it resets."""


class Pacer:
    """At most `per_minute` requests in any 60 seconds and `per_day` per UTC day."""

    def __init__(self, *, clock: Clock, sleep: Callable[[float], None] | None = None, per_minute: int = PER_MINUTE,
                 per_day: int = PER_DAY, sent_today: Callable[[str], int] | None = None) -> None:
        self.clock, self.sleep = clock, sleep or time.sleep
        self.per_minute, self.per_day, self.sent_today = per_minute, per_day, sent_today
        self.recent: deque[datetime] = deque()
        self.day: str | None = None
        self.day_count = 0

    def _roll_day(self, now: datetime) -> None:
        today = store.day_start(now)
        if today != self.day:
            self.day = today
            self.day_count = self.sent_today(today) if self.sent_today else 0

    def _drop_old(self, now: datetime) -> None:
        while self.recent and now - self.recent[0] >= WINDOW:
            self.recent.popleft()

    def wait(self, what: str) -> float:
        """Wait until one more request fits; the seconds waited. Raises DayFull (nothing is sent) when the UTC day's
        allowance is used up. One wait is always enough: after it the oldest request has left the window."""
        now = self.clock()
        self._roll_day(now)
        if self.day_count >= self.per_day:
            raise DayFull(f"{what}: {self.day_count} requests already sent today (UTC); the plan allows {self.per_day} "
                          "a day, and the count resets at 00:00 UTC (05:30 IST)")
        self._drop_old(now)
        if len(self.recent) < self.per_minute:
            return 0.0
        pause = max(0.0, (self.recent[0] + WINDOW - now).total_seconds())
        self.sleep(pause)
        self._drop_old(now + timedelta(seconds=pause))
        return pause

    def sent(self) -> None:
        """Count one request as sent now (right after sending)."""
        now = self.clock()
        self._roll_day(now)
        self.recent.append(now)
        self.day_count += 1
