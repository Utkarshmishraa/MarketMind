"""The T-1173 late-correction re-read of today's recent bars runs even while tail reads keep coming.

Root cause (found 5 Nov 2026): Piece.merge moved a piece's ``fetched_at`` to every tail read's time and its
``settled`` up to that read's clock, so bars read right after they closed were marked settled without ever being read
again, and a token read every minute ("to now") never went stale: the re-read after TODAY_TTL_SECONDS never ran and a
bar Kite corrected within its settle window kept its first value for good. Now each bar's own read time decides: the
oldest unsettled bar's read time starts the clock, and the re-read rides on the next tail read (no extra Kite call).
SIMULATED Kite only (a fetch callable serving synthetic minute bars), fixed clocks, no network, no sleeps.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from market_data import history_days as hd

START = datetime(2026, 10, 23, 9, 15)          # Friday, in session (naive IST)
T0 = datetime(2026, 10, 23, 11, 0, 30)
CORRECTED = datetime(2026, 10, 23, 10, 58)     # a bar Kite corrects shortly after it closed


def test_a_bar_corrected_within_its_settle_window_is_read_again_once():
    clock = {"now": T0, "wall": 1_000.0}
    calls: list[tuple[datetime, datetime]] = []
    corrected = {"on": False}

    async def fetch(start, end):
        calls.append((start, end))
        out, t = [], START
        while t <= min(end, clock["now"]):            # Kite answers every bar open <= to, the forming one too
            if t >= start:
                close = 105.0 if corrected["on"] and t == CORRECTED else 100.0
                out.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), 100, 106, 99, close, 10])
            t += timedelta(minutes=1)
        return out

    cache = hd.HistoryDays(None, wall=lambda: clock["wall"], now=lambda: clock["now"], quiet=lambda _now: None)

    def read() -> list:
        to = clock["now"].replace(microsecond=0)        # a chart tail read "to now" (strictly inside the forming bar)
        return asyncio.run(cache.get(256265, "minute", START, to, False, fetch, caller="test"))

    first = read()
    assert next(c for c in first if c[0].startswith("2026-10-23T10:58"))[4] == 100.0
    corrected["on"] = True                              # Kite's late correction of the 10:58 bar
    answers = []
    for minute in range(1, 7):                          # a read every minute for 6 minutes
        clock["now"] = T0 + timedelta(minutes=minute)
        clock["wall"] = 1_000.0 + 60 * minute
        answers.append(read())

    assert len(calls) == 7                              # one Kite call per read, as before: no extra call
    rereads = [c for c in calls[1:] if c[0] <= CORRECTED]
    assert len(rereads) == 1                            # read again once, after the settle window, not every minute
    assert calls.index(rereads[0]) == 5                 # the read at T0 + TODAY_TTL_SECONDS
    assert hd.TODAY_TTL_SECONDS == 300
    final = answers[-1]
    assert next(c for c in final if c[0].startswith("2026-10-23T10:58"))[4] == 105.0   # the correction is served
    # answers are otherwise unchanged: every minute bar from 09:15 to the forming one, in order, once
    opens = [c[0] for c in final]
    assert opens == sorted(set(opens)) and opens[0].startswith("2026-10-23T09:15") and opens[-1].startswith("2026-10-23T11:06")
