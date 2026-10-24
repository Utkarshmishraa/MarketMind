"""T-1600: when a stream tick may stand as an open position's LIVE price (the one rule; live_ticks.live_tick calls it).

Before: a tick was live for the whole quote age (``PERSONAL_QUOTE_MAX_AGE_SECONDS``, 30 s) measured on its exchange time.
A contract whose subscription went silent while the socket stayed up (other tokens still ticking, so no socket
watchdog fires) kept its frozen tick as the "live" price for up to 30 s: the stop / target checks ran on it, the REST
positions snapshot (a different, newer last_price) was ignored, and an alert came up to ~30 s late.

Now a tick is live only while BOTH hold:

* its exchange time is within the quote age (unchanged), and
* the engine RECEIVED it within ``TICK_SILENT_AFTER_SECONDS`` (5 s, UNCALIBRATED: a safety bound, not a market
  number), measured on the engine's receive time, so a slow exchange clock never counts as silence.

A silent contract's tick is then no longer live: ``live_ticks.last_tick`` decides it (kept only while the REST
last_price agrees, or the REST read is older than the tick), the tick path skips it and ``prices_need_rest`` brings the
3 s positions read back, so the stop checks run on REST within one pass. A quiet contract that simply has not traded
loses nothing: its last tick still stands as "no trade since" while REST agrees with it.
Pure: no I/O, no Kite call, no order API.
"""
from __future__ import annotations

import os
from datetime import datetime


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


TICK_SILENT_AFTER_SECONDS = _env_float("PERSONAL_TICK_SILENT_AFTER_SECONDS", 5.0)


def tick_is_live(at: datetime, recv: datetime, now: datetime, quote_max_age_s: float,
                 silent_after_s: float | None = None) -> bool:
    """True when a tick (exchange time ``at``, engine receive time ``recv``) may stand as the live price at ``now``."""
    silent = TICK_SILENT_AFTER_SECONDS if silent_after_s is None else float(silent_after_s)
    if abs((now - at).total_seconds()) > float(quote_max_age_s):
        return False
    return (now - recv).total_seconds() <= min(silent, float(quote_max_age_s))
