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

from ideas import observed_signals as ob
from ideas.ideas import barcache as bc
from ideas.ideas.barcache import BarCache
from ideas.ideas.series import IST, Bar
from ideas.ideas.store import IdeaStore
from ideas.observed_signals import ObservedSignals
from ideas.signal_router import _SCHEMA

FIRST = date(2026, 10, 1)


@pytest.fixture
def live(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        conn.executescript(_SCHEMA)
    return store


def add(live, sid, day: date, entry=100.0, stop=99.0):
    bar_open = datetime(day.year, day.month, day.day, 10, 20, tzinfo=ob.IST).isoformat()
    payload = {"trigger_close": entry, "invalidation": stop, "underlying_label": "NIFTY 50", "token": 256265,
               "trigger_bar": {"tf": "5m", "ts_open": bar_open}, "config_hash": "c41d", "conditions": []}
    with live.connect() as conn:
        conn.execute("INSERT INTO engine_signals (signal_id, session, symbol, side, bar_open, received_at, status, reason,"
                     " idea_id, would_be_json, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (sid, day.isoformat(), "NIFTY", "CE", bar_open, bar_open, "observed", "x", None, None,
                      json.dumps(payload)))


class Feed:
    def __init__(self):
        self.now = None

    async def fetch(self, symbol):
        return 100.4, None


def service(live, feed):
    return ObservedSignals(live, clock=lambda: feed.now, ltp_fetch=feed.fetch, window_end=lambda: ob.DEFAULT_EXIT)


def at(day: date, hh=11, mm=0):
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=ob.IST)


def test_day_roll_evicts_earlier_sessions_samples(live, monkeypatch):
    monkeypatch.setattr(ob, "MEMO_SECONDS", 0)
    monkeypatch.setattr(ob, "SERVE_STALE_SECONDS", 0)   # T-2301: every read builds (no kept view served)
    feed = Feed()
    svc = service(live, feed)
    # T-2616: trading days only (the sample worker samples while prices can move; 2 Oct 2026 is an NSE holiday)
    days = [date(2026, 10, 1), date(2026, 10, 5), date(2026, 10, 6), date(2026, 10, 7)]
    for i, day in enumerate(days[:3]):
        add(live, f"sig{i}", day)
        feed.now = at(day)
        asyncio.run(svc.sample_pass(feed.now))     # live session: the sample worker samples the signal (T-2616)
        assert f"sig{i}" in svc.cache._last
    assert set(svc.cache._last) == {"sig2"}, "each day roll drops the previous session's samples"
    feed.now = at(days[3])
    asyncio.run(svc.view())                       # day 4 has no signal of its own
    for store in (svc.cache._bars, svc.cache._last, svc.cache._first, svc.cache._count, svc.cache._changed):
        assert store == {}
    old = asyncio.run(svc.view(days[2].isoformat()))   # still answers, from the store
    sig = old["signals"][0]
    assert old["session"] == days[2].isoformat() and sig["id"] == "sig2" and sig["closed"] is True


def test_view_memo_keeps_three_latest_sessions_and_older_views_stay_correct(live, monkeypatch):
    monkeypatch.setattr(ob, "MEMO_SECONDS", 3600)
    feed = Feed()
    svc = service(live, feed)
    days = [FIRST + timedelta(days=i) for i in range(10)]
    for i, day in enumerate(days):
        add(live, f"s{i:02d}", day, entry=100.0 + i, stop=99.0 + i)
    feed.now = at(days[-1], 16, 0)                # after the close of the latest session
    for day in days:
        asyncio.run(svc.view(day.isoformat()))
        assert len(svc._memo) <= ob.MEMO_SESSIONS
    assert ob.MEMO_SESSIONS == 3
    assert sorted(svc._memo) == [d.isoformat() for d in days[-3:]]
    oldest = asyncio.run(svc.view(days[0].isoformat()))
    assert oldest["session"] == days[0].isoformat()
    assert [(s["id"], s["entry"], s["stop"]) for s in oldest["signals"]] == [("s00", 100.0, 99.0)]
    assert days[0].isoformat() not in svc._memo and len(svc._memo) == 3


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
