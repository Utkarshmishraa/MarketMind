"""T-2273: a historical read never re-parses the timestamps of the bars market-data already holds, and its answer is
the same bars as before.

Live 2-4 Nov 2026: /api/market/historical p95 0.6-3.2 s in session. Besides the Kite wait of a miss, every read whose
window was held except for its newest bar (the Desk chart's 20-day minute window, decisions' long windows) re-parsed
the timestamp of EVERY held and fetched bar on the event loop to splice the fetched tail in: 7,410 bars = 13.7 ms of
loop time per read (local, 5 Nov), during which no other request of the service runs. SIMULATED Kite (a fake ``fetch``
that answers every minute bar of its range), fixed clocks, no disk."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from market_data import history_days as hd
from market_data.options import IST

DAYS = [d for d in (datetime(2026, 10, 5) + timedelta(days=k) for k in range(30)) if d.weekday() < 5][:15]


def _bars(lo: datetime, hi: datetime) -> list:
    out, t = [], lo.replace(second=0)
    while t <= hi:
        if t.weekday() < 5 and (9, 15) <= (t.hour, t.minute) <= (15, 29):
            p = 100 + (t.toordinal() % 7) + t.minute / 100
            out.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), p, p + 1, p - 1, p + 0.5, t.minute])
        t += timedelta(minutes=1)
    return out


def _end(now: datetime) -> datetime:
    """``to`` inside the last closed minute bar (decisions' completed_end shape)."""
    return now.replace(tzinfo=None, second=0) - timedelta(minutes=1) + timedelta(seconds=59)


def test_tail_reads_answer_exactly_the_bars_kite_has_in_the_window():
    """Old and new code agree with Kite's own answer for every window shape: whole held, held + tail, a hole in the
    middle (an evicted day), and a window that starts mid-history."""
    clock = [DAYS[-1].replace(hour=11, minute=0, second=20, tzinfo=IST)]
    cache = hd.HistoryDays(None, now=lambda: clock[0], quiet=lambda _n: None)

    async def fetch(a, b):
        return _bars(a, b)

    async def run():
        starts = [DAYS[0].replace(hour=9, minute=15), DAYS[3].replace(hour=9, minute=0), DAYS[7].replace(hour=12, minute=1)]
        for step in range(12):
            clock[0] += timedelta(minutes=1 + step % 3)
            if step == 6:                                     # a held day leaves memory: a hole between held days
                cache._pieces.pop(("5", "minute", 0, DAYS[5].date()))
            for start in starts:
                got = await cache.get(5, "minute", start, _end(clock[0]), False, fetch)
                assert got == _bars(start, _end(clock[0])), (step, start)
    asyncio.run(run())


def test_a_tail_miss_parses_only_the_fetched_bars(monkeypatch):
    clock = [DAYS[-1].replace(hour=13, minute=0, second=20, tzinfo=IST)]
    cache = hd.HistoryDays(None, now=lambda: clock[0], quiet=lambda _n: None)
    fetched: list[int] = []

    async def fetch(a, b):
        rows = _bars(a, b)
        fetched.append(len(rows))
        return rows
    start = DAYS[0].replace(hour=9, minute=15)

    async def run():
        await cache.get(5, "minute", start, _end(clock[0]), False, fetch)
        parsed = [0]
        real = hd.bar_open

        def counting(value):
            parsed[0] += 1
            return real(value)
        monkeypatch.setattr(hd, "bar_open", counting)
        clock[0] += timedelta(minutes=1)
        rows = await cache.get(5, "minute", start, _end(clock[0]), False, fetch)
        return rows, parsed[0]

    rows, parsed = asyncio.run(run())
    assert len(rows) > 5000 and fetched[-1] == 1                # one new bar asked of Kite
    # old code: every held bar parsed twice more to splice the tail in (> 10,000 here) plus the piece re-sort
    assert parsed <= 2 * fetched[-1]
