"""Owner 16 Nov 2026: Kite history is fetched once, then only what changed is appended. Audit 17 Nov 2026
(local-data/reviews/2026-11-17-db-backend-audit.md section 4): market-data stored no EMPTY answer for a token never seen
with bars (an option that did not trade), so every later read asked Kite again; and the batch jobs' exact windows filled
the one least-recently-used exact-window cache, pushing out the interactive readers' windows (Sat 14 Nov: one minute
series asked 54 times during the band backfill). SIMULATED Kite (a counting fake), fixed clocks, temp folders, no
network, no sleeps. Each test fails on the code before this change."""
from __future__ import annotations

import asyncio
from datetime import datetime

from market_data import history_days as hd
from market_data.options import IST

EVENING = datetime(2026, 11, 16, 20, 0, tzinfo=IST)       # Mon 16 Nov, market closed and settled
FRI_START, FRI_END = datetime(2026, 11, 13), datetime(2026, 11, 13, 15, 59, 59)   # all of Fri 13 Nov (F&O to 15:40)


def _days(tmp_path, now=EVENING):
    return hd.HistoryDays(tmp_path / "history_days.sqlite3", now=lambda: now, wall=lambda: now.timestamp())


def test_an_empty_answer_for_a_closed_day_is_never_asked_again_not_even_after_a_restart(tmp_path):
    calls = []

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return []

    async def run():
        days = _days(tmp_path)
        first = await days.get(9_000_001, "minute", FRI_START, FRI_END, False, fetch, caller="replay-lab")
        again = await days.get(9_000_001, "minute", FRI_START, FRI_END, False, fetch, caller="replay-lab")
        await asyncio.get_running_loop().run_in_executor(None, lambda: days.disk.pool.submit(lambda: None).result())
        restarted = await _days(tmp_path).get(9_000_001, "minute", FRI_START, FRI_END, False, fetch)
        return first, again, restarted, days.counters["empty_recorded"]
    first, again, restarted, recorded = asyncio.run(run())
    assert first == again == restarted == []
    assert len(calls) == 1 and recorded == 1                 # old code: 3 Kite calls (the empty answer was not stored)


def test_an_empty_same_evening_day_candle_is_not_final_and_is_asked_again(tmp_path):
    calls = []

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return []

    async def run():
        days = _days(tmp_path)
        start, end = datetime(2026, 11, 16), datetime(2026, 11, 16, 23, 59, 59)
        await days.get(9_000_002, "day", start, end, False, fetch)
        await days.get(9_000_002, "day", start, end, False, fetch)
        return days.counters["empty_recorded"]
    assert asyncio.run(run()) == 0 and len(calls) == 2       # the day candle is provisional until the next morning


def test_batch_windows_no_longer_push_an_interactive_exact_window_out(tmp_path):
    calls = {"orchestrator": 0, "replay-lab": 0}
    bar = [["2026-11-13T09:15:00+0530", 1, 1, 1, 1, 1]]

    def fetch_for(caller):
        async def fetch(lo, hi):
            calls[caller] += 1
            return bar
        return fetch

    async def run():
        days = hd.HistoryDays(None, now=lambda: EVENING, wall=lambda: EVENING.timestamp())
        # a 'to' on a bar open (15:00:00) is an exact window
        window = (datetime(2026, 11, 13, 9, 15), datetime(2026, 11, 13, 15, 0))
        await days.get(177665, "minute", *window, False, fetch_for("orchestrator"), caller="orchestrator-candles")
        for k in range(hd.MAX_EXACT_ENTRIES + 50):          # the band backfill: ~1,000 distinct exact windows
            await days.get(10_000 + k, "minute", datetime(2026, 11, 13), datetime(2026, 11, 13, 16, 0), False,
                           fetch_for("replay-lab"), caller="replay-lab")
        await days.get(177665, "minute", *window, False, fetch_for("orchestrator"), caller="orchestrator-candles")
    asyncio.run(run())
    assert calls["orchestrator"] == 1                         # old code: 2 (evicted by the batch windows)


def test_the_evenings_day_candle_is_read_once_for_every_reader_then_once_more_when_final(tmp_path):
    """Audit 17 Nov: ideas, the backtest and the replay tools each asked Kite for the same newest day candle every
    evening (today's day candle was never held: its bar 'ends' at midnight). Now the quiet session's day candle read
    after it stopped moving serves every reader through the night; the next morning, when it is no longer
    provisional, one read takes Kite's final candle, and then it is final."""
    clock = {"now": EVENING}
    calls = []
    rows = [[f"2026-11-{d:02d}T00:00:00+0530", 1, 1, 1, float(d), 1] for d in (10, 11, 12, 13, 16)]

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [r for r in rows if lo <= hd.bar_open(r[0]) <= hi]

    async def run():
        days = hd.HistoryDays(tmp_path / "history_days.sqlite3", now=lambda: clock["now"],
                              wall=lambda: clock["now"].timestamp())
        window = (datetime(2026, 11, 10), datetime(2026, 11, 16, 23, 59, 59))
        await days.get(256265, "day", *window, False, fetch, caller="orchestrator-candles")
        clock["now"] = EVENING.replace(hour=23)                                   # the backtest and replay tools
        backtest = await days.get(256265, "day", *window, False, fetch, caller="backtest")
        await days.get(256265, "day", *window, False, fetch, caller="replay-lab")
        evening_calls = len(calls)
        clock["now"] = datetime(2026, 11, 17, 8, 30, tzinfo=IST)                  # no longer provisional
        await days.get(256265, "day", *window, False, fetch, caller="backtest")
        await days.get(256265, "day", *window, False, fetch, caller="replay-lab")
        return backtest, evening_calls
    backtest, evening_calls = asyncio.run(run())
    assert backtest[-1][4] == 16.0 and evening_calls == 1      # old code: 3 (each reader asked Kite)
    assert len(calls) == 2 and calls[1][0] == datetime(2026, 11, 16)   # the morning read: the provisional day only
