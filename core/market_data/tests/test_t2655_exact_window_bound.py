"""Runtime review 4 Nov item 15: market-data sat at 610-623 MB of its 640 MB after the close. The exact-window cache
(windows with ambiguous edges, kept whole) was bounded by 1,024 entries only, so the after-close history fetch (about
984 distinct day / 5-minute windows ending yesterday 16:00, each a few hundred candles, never read twice) stayed in
memory for good. It is now bounded by candles too, least recently used first; an evicted window is read again from
Kite with the same answer. Counted with a fake fetch and a fixed clock (no Kite, no timing)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from market_data import history_days as hd
from market_data.options import IST

NOW = datetime(2026, 11, 4, 16, 30, tzinfo=IST)          # after the close
END = datetime(2026, 11, 3, 16, 0)                       # yesterday 16:00: an exact window (not a day's 23:59)


def _window(token: int):
    return token, "day", END - timedelta(days=400), END, True


def _cache(max_exact_candles: int):
    calls: list[int] = []

    def fetch_for(token):
        async def fetch(start, end):
            calls.append(token)
            return [[f"2026-10-{1 + i % 28:02d}T00:00:00+0530", 1.0, 2.0, 0.5, 1.5, i, 0] for i in range(300)]
        return fetch
    days = hd.HistoryDays(None, max_exact_candles=max_exact_candles, wall=lambda: 0.0, now=lambda: NOW,
                          quiet=lambda now: None)
    return days, calls, fetch_for


def _get(days, fetch_for, token):
    # an interactive caller: since 16 Nov 2026 a batch caller's (replay-lab) exact windows are not held at all
    return asyncio.run(days.get(*_window(token), fetch_for(token), caller="orchestrator-candles"))


def test_after_close_windows_are_bounded_by_candles_not_entries():
    days, calls, fetch_for = _cache(max_exact_candles=1_000)   # 3 windows of 300 candles fit, a 4th does not
    for token in range(50):                                    # 50 windows, each read once (the after-close fetch)
        _get(days, fetch_for, token)
    stats = days.stats()
    assert len(calls) == 50
    assert stats["exact_entries"] == 3 and stats["exact_candles"] == 900 <= stats["limits"]["max_exact_candles"]
    assert stats["exact_evicted"] == 47


def test_least_recently_used_window_leaves_first_and_answers_do_not_change():
    days, calls, fetch_for = _cache(max_exact_candles=900)
    first = _get(days, fetch_for, 1)
    _get(days, fetch_for, 2)
    _get(days, fetch_for, 3)
    assert _get(days, fetch_for, 1) == first and calls == [1, 2, 3]   # held: no Kite call, now the newest
    _get(days, fetch_for, 4)                                          # evicts 2, the least recently used
    assert _get(days, fetch_for, 1) == first and _get(days, fetch_for, 3) and calls == [1, 2, 3, 4]
    assert _get(days, fetch_for, 2) and calls == [1, 2, 3, 4, 2]      # read again from Kite: the same bars
    assert days.stats()["exact_candles"] == 900


def test_a_window_larger_than_the_bound_is_served_but_not_kept():
    days, calls, fetch_for = _cache(max_exact_candles=100)
    assert len(_get(days, fetch_for, 7)) == 300 and len(_get(days, fetch_for, 7)) == 300
    assert calls == [7, 7] and days.stats()["exact_entries"] == 0 and days.stats()["exact_candles"] == 0
