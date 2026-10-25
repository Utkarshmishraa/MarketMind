"""One warning per outage, one info line when it ends (T-1290, shared by T-1467).

A read that fails on every poll during a brief outage used to log one WARN per poll (live 23 Oct 12:25-12:31 IST:
21 'Your Kite positions could not be read' lines, 10 option-chain snapshot lines, 2 order-history lines in six
minutes). ``IncidentLog`` turns that into ONE warning when the key starts failing (with the error and, when given, the
retry state as key=value pairs so the console line keeps them), the repeats only counted (debug), and one info line
``<event>_recovered`` with the failure count and the outage length when the key answers again. Nothing is hidden: the
first failure is still a WARN and the recovery says how long it lasted.

T-1834 (the ideas stop watch kept its own copy of this in an uninitialised ``getattr`` state): two options let a
long-lived incident use this one class. ``summary_every_s`` logs ``<event>_still_failing`` (info, with the latest error)
at most that often while a key stays open; ``failed(..., worse=True)`` logs the WARN once more when an open incident gets
worse (e.g. quotes go missing inside a staleness incident), and only on the change from not-worse to worse. ``at`` gives
the time in seconds when the caller decides on its own clock (otherwise ``monotonic()``).
"""
from __future__ import annotations

import logging
import time
from typing import Callable


class IncidentLog:
    def __init__(self, logger: logging.Logger, event: str, monotonic: Callable[[], float] = time.monotonic,
                 summary_every_s: float | None = None):
        self.logger, self.event, self.monotonic, self.open = logger, event, monotonic, {}
        self.summary_every_s = summary_every_s

    def failed(self, key: str, error: str, *, worse: bool = False, at: float | None = None, **retry) -> bool:
        """Record one failure of ``key``; True when it logged a WARN (the incident opened, or an open one got
        ``worse``). ``retry`` fields (e.g. ``next_try_s=3``) say what happens next and are logged with that warning."""
        clock = (lambda: at) if at is not None else self.monotonic   # read only when a time is needed
        state = self.open.get(key)
        where = f"symbol={key} " if key else ""
        if state is None or (worse and not state["worse"]):
            now = clock()
            if state is None:
                state = self.open[key] = {"since": now, "count": 0}
            state.update(count=state["count"] + 1, worse=worse, reported=now)
            extra = "".join(f" {k}={v}" for k, v in retry.items())
            self.logger.warning("%s %serror=%s%s repeats=counted_until_recovered", self.event, where, error, extra)
            return True
        state.update(count=state["count"] + 1, worse=worse)
        now = clock() if self.summary_every_s is not None else None
        if now is not None and now - state["reported"] >= self.summary_every_s:
            self.logger.info("%s_still_failing %sfailures=%d over_s=%.0f error=%s", self.event, where, state["count"],
                             now - state["since"], error)
            state["reported"] = now
        else:
            self.logger.debug("%s %serror=%s repeat=%d", self.event, where, error, state["count"])
        return False

    def recovered(self, key: str, *, at: float | None = None) -> bool:
        """``key`` answered: True (and one info line with the count and length) when it closed an open incident."""
        state = self.open.pop(key, None)
        if state is None:
            return False
        now = self.monotonic() if at is None else at
        self.logger.info("%s_recovered %sfailures=%d over_s=%.0f", self.event, f"symbol={key} " if key else "",
                         state["count"], now - state["since"])
        return True
