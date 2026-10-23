"""One warning per outage, one info line when it ends (T-1290, shared by T-1467).

A read that fails on every poll during a brief outage used to log one WARN per poll (live 23 Oct 12:25-12:31 IST:
21 'Your Kite positions could not be read' lines, 10 option-chain snapshot lines, 2 order-history lines in six
minutes). ``IncidentLog`` turns that into ONE warning when the key starts failing (with the error and, when given, the
retry state as key=value pairs so the console line keeps them), the repeats only counted (debug), and one info line
``<event>_recovered`` with the failure count and the outage length when the key answers again. Nothing is hidden: the
first failure is still a WARN and the recovery says how long it lasted.
"""
from __future__ import annotations

import logging
import time
from typing import Callable


class IncidentLog:
    def __init__(self, logger: logging.Logger, event: str, monotonic: Callable[[], float] = time.monotonic):
        self.logger, self.event, self.monotonic, self.open = logger, event, monotonic, {}

    def failed(self, key: str, error: str, **retry) -> bool:
        """Record one failure of ``key``; True when it opened an incident (the one WARN was logged). ``retry`` fields
        (e.g. ``next_try_s=3``) say what happens next and are logged with that warning."""
        state = self.open.get(key)
        where = f"symbol={key} " if key else ""
        if state is None:
            self.open[key] = {"since": self.monotonic(), "count": 1}
            extra = "".join(f" {k}={v}" for k, v in retry.items())
            self.logger.warning("%s %serror=%s%s repeats=counted_until_recovered", self.event, where, error, extra)
            return True
        state["count"] += 1
        self.logger.debug("%s %serror=%s repeat=%d", self.event, where, error, state["count"])
        return False

    def recovered(self, key: str) -> bool:
        """``key`` answered: True (and one info line with the count and length) when it closed an open incident."""
        state = self.open.pop(key, None)
        if state is None:
            return False
        self.logger.info("%s_recovered %sfailures=%d over_s=%.0f", self.event, f"symbol={key} " if key else "",
                         state["count"], self.monotonic() - state["since"])
        return True
