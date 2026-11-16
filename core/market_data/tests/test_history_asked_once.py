"""Owner 16 Nov 2026: Kite history is fetched once, then only what changed is appended. Audit 17 Nov 2026
(local-data/reviews/2026-11-17-db-backend-audit.md section 4): market-data stored no EMPTY answer for a token never seen
with bars (an option that did not trade), so every later read asked Kite again; and the batch jobs' exact windows filled
the one least-recently-used exact-window cache, pushing out the interactive readers' windows (Sat 14 Nov: one minute
series asked 54 times during the band backfill). SIMULATED Kite (a counting fake), fixed clocks, temp folders, no
network, no sleeps. Each test fails on the code before this change."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

from market_data import history_days as hd
from market_data.options import IST

EVENING = datetime(2026, 11, 16, 20, 0, tzinfo=IST)       # Mon 16 Nov, market closed and settled
FRI_START, FRI_END = datetime(2026, 11, 13), datetime(2026, 11, 13, 15, 59, 59)   # all of Fri 13 Nov (F&O to 15:40)


def _days(tmp_path, now=EVENING):
    return hd.HistoryDays(tmp_path / "history_days.sqlite3", now=lambda: now, wall=lambda: now.timestamp())


async def _flush(days) -> None:
    await asyncio.get_running_loop().run_in_executor(None, lambda: days.disk.pool.submit(lambda: None).result())


def test_an_empty_answer_for_a_closed_day_is_settled_by_a_second_one_and_then_never_asked_again(tmp_path):
    """Before: every read asked Kite again (the empty answer was not stored). Second review C: one empty answer is
    provisional (``_known`` is empty after a restart, so 'never seen with bars' proves little): it is asked again after
    TODAY_TTL_SECONDS, also after a restart; the second empty answer settles it for good."""
    calls = []

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return []

    async def run():
        days = _days(tmp_path)
        await days.get(9_000_001, "minute", FRI_START, FRI_END, False, fetch, caller="replay-lab")
        await days.get(9_000_001, "minute", FRI_START, FRI_END, False, fetch, caller="replay-lab")   # inside the TTL
        await _flush(days)
        once = len(calls)
        later = EVENING + timedelta(seconds=hd.TODAY_TTL_SECONDS)
        restarted = _days(tmp_path, later)                                   # one empty answer after a restart ...
        await restarted.get(9_000_001, "minute", FRI_START, FRI_END, False, fetch, caller="replay-lab")
        await _flush(restarted)
        second = len(calls)
        final = _days(tmp_path, later + timedelta(hours=1))
        await final.get(9_000_001, "minute", FRI_START, FRI_END, False, fetch, caller="replay-lab")
        return once, second, restarted.counters["empty_recorded"]
    once, second, recorded = asyncio.run(run())
    assert once == 1                                         # held empty inside the TTL
    assert second == 2                                       # ... is asked again (first review fix: 1, permanent)
    assert len(calls) == 2 and recorded == 1                 # the second settles it: never asked again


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


# ------------------------------------------------------------------------------------------- review 17 Nov fixes
WINDOW = (datetime(2026, 11, 10), datetime(2026, 11, 16, 23, 59, 59))
DAY_ROWS = [[f"2026-11-{d:02d}T00:00:00+0530", 1, 1, 1, float(d), 1] for d in (10, 11, 12, 13, 16)]


def _day_cache(tmp_path, clock):
    return hd.HistoryDays(tmp_path / "history_days.sqlite3", now=lambda: clock["now"],
                          wall=lambda: clock["now"].timestamp())


def test_a_known_tokens_day_candle_answered_empty_in_the_morning_is_asked_again(tmp_path):
    """Review finding 1: the evening candle held, Kite answers [] at 08:05 (a transient): the old fix merged it as an
    empty, final piece and served 16 Nov empty all session. Now the held candle stays and the day is asked again."""
    clock, calls, answer = {"now": EVENING}, [], {"rows": DAY_ROWS}

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [r for r in answer["rows"] if lo <= hd.bar_open(r[0]) <= hi]

    async def run():
        days = _day_cache(tmp_path, clock)
        await days.get(256265, "day", *WINDOW, False, fetch)                          # evening: held for the night
        answer["rows"] = DAY_ROWS[:-1]                                                # Kite drops 16 Nov for a moment
        clock["now"] = datetime(2026, 11, 17, 8, 5, tzinfo=IST)
        morning = await days.get(256265, "day", *WINDOW, False, fetch)
        answer["rows"] = DAY_ROWS
        clock["now"] = datetime(2026, 11, 17, 10, 0, tzinfo=IST)
        later = await days.get(256265, "day", *WINDOW, False, fetch)
        return morning, later
    morning, later = asyncio.run(run())
    assert len(calls) == 3                                    # the 10:00 read asked Kite (old fix: 2, served empty)
    assert morning[-1][4] == 13.0 and later[-1][4] == 16.0   # the 08:05 read gets Kite's answer; 10:00 the candle


def test_the_night_hold_reads_once_more_after_midnight_and_held_never_returns_the_provisional_candle(tmp_path):
    """Review finding 4: held() (the no-Kite fallback) returned the evening's provisional close unlabelled, and the hold
    hid an evening correction from the night jobs. Now held() leaves it out, and the first read after midnight asks
    Kite once more (then that read is held until the morning)."""
    clock, calls = {"now": EVENING}, []

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [r for r in DAY_ROWS if lo <= hd.bar_open(r[0]) <= hi]

    async def run():
        days = _day_cache(tmp_path, clock)
        await days.get(256265, "day", *WINDOW, False, fetch)
        fallback = await days.held(256265, "day", *WINDOW, False)
        clock["now"] = datetime(2026, 11, 17, 1, 30, tzinfo=IST)                     # the night jobs
        await days.get(256265, "day", *WINDOW, False, fetch, caller="backtest")
        await days.get(256265, "day", *WINDOW, False, fetch, caller="replay-lab")
        return fallback
    fallback = asyncio.run(run())
    assert [r[0][:10] for r in fallback] == ["2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13"]   # no 16 Nov
    assert len(calls) == 2                                    # evening + one after midnight (old fix: 1)


def test_an_empty_answer_of_the_night_is_not_final(tmp_path):
    """Review finding 2 (market-data side): an empty answer asked at 01:30 for the session that closed the evening
    before (Kite's 5 Nov 01:37 transient) is not recorded: the next read asks again."""
    calls = []

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return []

    async def run():
        days = _days(tmp_path, datetime(2026, 11, 17, 1, 30, tzinfo=IST))
        span = (datetime(2026, 11, 16), datetime(2026, 11, 16, 15, 59, 59))
        await days.get(9_000_003, "minute", *span, False, fetch, caller="replay-lab")
        await days.get(9_000_003, "minute", *span, False, fetch, caller="replay-lab")
        return days.counters["empty_recorded"]
    assert asyncio.run(run()) == 0 and len(calls) == 2


def test_a_repeated_batch_window_is_held_in_its_own_pool(tmp_path):
    """Review finding 5: batch windows were not held at all, so a repeat (Test a day in session) asked Kite again."""
    calls = []

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [["2026-11-13T09:15:00+0530", 1, 1, 1, 1, 1]]

    async def run():
        days = hd.HistoryDays(None, now=lambda: EVENING, wall=lambda: EVENING.timestamp())
        window = (datetime(2026, 11, 13), datetime(2026, 11, 13, 16, 0))
        await days.get(10_001, "minute", *window, False, fetch, caller="replay-lab")
        await days.get(10_001, "minute", *window, False, fetch, caller="replay-lab")
        for k in range(hd.MAX_BATCH_EXACT_ENTRIES + 5):                   # the pool is bounded
            await days.get(20_000 + k, "minute", *window, False, fetch, caller="replay-lab")
        return days.stats()
    stats = asyncio.run(run())
    assert len(calls) == 1 + hd.MAX_BATCH_EXACT_ENTRIES + 5
    assert stats["batch_exact_entries"] == hd.MAX_BATCH_EXACT_ENTRIES


def test_empty_pieces_are_bounded_by_count_and_candle_pieces_are_not(tmp_path, monkeypatch):
    """Review finding 6: an empty piece weighs no candle, so the candle bound never evicted it. Second review A: the
    count bound is for EMPTY pieces only: ideas holds ~750 names x several hundred one-candle day pieces."""
    days = hd.HistoryDays(None, now=lambda: EVENING, wall=lambda: EVENING.timestamp())
    first = date(2020, 1, 1)
    for k in range(150_000):
        d = first + timedelta(days=k % 1500)
        opened = datetime(d.year, d.month, d.day)
        candle = [f"{d.isoformat()}T00:00:00+0530", 1, 1, 1, 1, 1]
        days._put((str(k // 1500), "day", 0, d), hd.Piece(opened, opened, opened, 0.0, [candle], [opened]))
    assert days.stats()["entries"] == 150_000                # all held (first review fix: capped at 100,000)
    monkeypatch.setattr(hd, "MAX_EMPTY_PIECES", 5)

    async def fetch(lo, hi):
        return []

    async def run():
        days = _days(tmp_path)
        for k in range(12):
            await days.get(9_100_000 + k, "minute", FRI_START, FRI_END, False, fetch, caller="replay-lab")
        await asyncio.get_running_loop().run_in_executor(None, lambda: days.disk.pool.submit(lambda: None).result())
        return days.stats()
    stats = asyncio.run(run())
    assert stats["entries"] == 5 and stats["empty_once"] == 12 and stats["disk"]["asked_rows"] == 12


def test_a_known_tokens_empty_answer_is_re_asked_after_the_ttl_not_on_every_read(tmp_path):
    """Second review B: live re-asks an owed empty day candle every 300 s; the first review fix asked on every read (a
    Kite outage: one call per name per scan). Now the held candle is served for TODAY_TTL_SECONDS after an empty answer."""
    clock, calls, answer = {"now": EVENING}, [], {"rows": DAY_ROWS}

    async def fetch(lo, hi):
        calls.append((lo, hi))
        return [r for r in answer["rows"] if lo <= hd.bar_open(r[0]) <= hi]

    async def run():
        days = _day_cache(tmp_path, clock)
        await days.get(256265, "day", *WINDOW, False, fetch)                          # evening: held
        answer["rows"] = DAY_ROWS[:-1]                                                # Kite drops 16 Nov
        morning = datetime(2026, 11, 17, 8, 5, tzinfo=IST)
        clock["now"] = morning
        await days.get(256265, "day", *WINDOW, False, fetch)                          # asks: empty
        clock["now"] = morning + timedelta(seconds=60)
        inside = await days.get(256265, "day", *WINDOW, False, fetch)                 # inside the TTL: no call
        calls_inside = len(calls)
        clock["now"] = morning + timedelta(seconds=hd.TODAY_TTL_SECONDS + 1)
        await days.get(256265, "day", *WINDOW, False, fetch)                          # after it: one more
        return inside, calls_inside
    inside, calls_inside = asyncio.run(run())
    assert calls_inside == 2 and inside[-1][4] == 16.0        # first review fix: 3 (asked on every read)
    assert len(calls) == 3
