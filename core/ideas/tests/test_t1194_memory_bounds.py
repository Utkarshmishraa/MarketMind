"""T-1194: the decisions service's in-memory caches stay bounded over a session and across day rolls.

* observed signals: LTP samples of earlier sessions are evicted at the day roll, and built views are kept for the
  MEMO_SESSIONS latest session dates only; an older session's view is rebuilt from the store and stays correct.
* ideas: the 1m/5m Bar has no per-instance __dict__ (slots), and BarCache.bars() never re-sorts the series on a read
  while returning exactly what the old sort-on-read returned.
"""
import asyncio
import json
import random
import tracemalloc
from datetime import date, datetime, timedelta

import pytest

from ideas.ideas import barcache as bc
from ideas.ideas.barcache import BarCache
from shared.session import IST
from shared.contracts.bar import Bar

FIRST = date(2026, 10, 1)


def test_bar_has_slots_and_no_instance_dict():
    bar = Bar(datetime(2026, 10, 6, 9, 15, tzinfo=IST), 1.0, 2.0, 0.5, 1.5, 10.0)
    assert not hasattr(bar, "__dict__")
    assert bar.session == date(2026, 10, 6)
    with pytest.raises(Exception):
        bar.close = 3.0                            # still frozen


def _ref_bars(rows: dict, start):
    return [b for ts, b in sorted(rows.items()) if ts >= start]


def test_barcache_bars_match_sorted_reference_for_out_of_order_merges(monkeypatch):
    rng = random.Random(1194)
    base = datetime(2026, 10, 6, 9, 15, tzinfo=IST)
    start = base
    cache, ref = BarCache(), {}
    minutes = list(range(375))
    rng.shuffle(minutes)
    for chunk in range(0, 375, 25):
        fresh = [Bar(base + timedelta(minutes=m), m, m + 1, m - 1, m + 0.5, 1.0) for m in minutes[chunk:chunk + 25]]
        fresh.append(Bar(fresh[0].ts, -1.0, 0.0, -2.0, -0.5, 2.0))   # a re-sent bar replaces the earlier copy
        cache.merge(256265, "1m", start, fresh, replace=False)
        for bar in fresh:
            ref[bar.ts] = bar
    for offset in (0, 1, 100, 374, 375, -5):
        s = base + timedelta(minutes=offset)
        assert cache.bars(256265, "1m", s) == _ref_bars(ref, s)
    # a later start trims bars before the horizon exactly as before
    later = base + timedelta(minutes=50)
    cache.merge(256265, "1m", later, [], replace=True)
    assert cache.bars(256265, "1m", base) == []
    cache.merge(256265, "1m", later, [Bar(base + timedelta(minutes=m), 0, 0, 0, 0, 0) for m in (60, 10, 55, 70)],
                replace=False)
    assert [b.ts for b in cache.bars(256265, "1m", base)] == [base + timedelta(minutes=m) for m in (55, 60, 70)]
    assert cache.fetch_window(256265, "1m", later, base + timedelta(minutes=71)) is None
    assert cache.bars(1, "1m", base) == []


def test_barcache_read_never_sorts(monkeypatch):
    cache = BarCache()
    base = datetime(2026, 10, 6, 9, 15, tzinfo=IST)
    cache.merge(1, "1m", base, [Bar(base + timedelta(minutes=m), 1, 1, 1, 1, 1) for m in (3, 1, 2)], replace=False)

    def boom(*a, **k):
        raise AssertionError("bars() re-sorted the whole series")
    monkeypatch.setattr(bc, "sorted", boom, raising=False)
    assert [b.ts.minute for b in cache.bars(1, "1m", base)] == [16, 17, 18]


def test_synthetic_session_bar_cache_memory_budget():
    """300 underlyings x a full 375-minute session of 1m bars stays within the budget (slots Bar)."""
    base = datetime(2026, 10, 6, 9, 15, tzinfo=IST)
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        cache = BarCache()
        for token in range(300):
            for m in range(0, 375, 5):            # a pass merges each new 5-minute batch
                fresh = [Bar(base + timedelta(minutes=m + k), 100.0 + k, 101.0 + k, 99.0 + k, 100.5 + k, 1000.0 + k)
                         for k in range(5)]
                cache.merge(token, "1m", base, fresh, replace=False)
        used = tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()
    assert cache.stats() == {"series": 300, "bars": 300 * 375}
    assert used < BUDGET_BYTES, f"{used / 2**20:.1f} MiB for one synthetic session"


BUDGET_BYTES = 40 * 2**20
