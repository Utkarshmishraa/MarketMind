"""T-4043 (19 Nov 2026, build a85f0aa3: market-data 301 MB at 09:04 -> 473 MB at 13:05 of 640, ~60 MB an hour, no plateau).

Root cause: every cache was inside its own cap (the caps' sum, 503 MB, is a design total) and three things the caps do not
see made up the rest: SQLite's page caches (one connection per worker thread, up to 2 MB each; asyncio's default pool is
26 threads on the 22-CPU VM: 58 MB by SQLite's own counter), the pool's threads, and glibc. Nothing measured the resident
set and let go of anything when it came close to the container limit. Now SQLite's soft heap limit holds all page caches
inside one size, the pool is pinned, and a governor sheds the caches that can be rebuilt when the MEASURED resident set
reaches a share of the limit. Synthetic data, fixed numbers, no network.
"""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta

from market_data import history_api, history_days as hd, memory_budget
from market_data.options import IST
from market_data.snapshots import SnapshotStore
from shared import memory_trim

DAY = "2026-11-18"
FRONT, NEXT = "2026-11-24", "2026-12-01"


def _chain(symbol: str, expiry: str, minute: int) -> dict:
    def side(k):
        return {"lastPrice": 100.0 + minute + k, "bidprice": 99.0, "askPrice": 101.0, "openInterest": 1000 + 7 * minute + k,
                "changeinOpenInterest": minute, "totalTradedVolume": 10.0 * minute, "impliedVolatility": 12.0}
    return {"symbol": symbol, "expiry": expiry, "source": "KITE_LIVE", "spot_price": 25000.0 + minute,
            "atm_strike": 25000.0, "timestamp": None,
            "strikes": [{"strikePrice": 25000.0 + 50 * k, "CE": side(k), "PE": side(-k)} for k in range(-10, 11)]}


def _record(store: SnapshotStore, symbol: str, minute: int) -> None:
    at = datetime.fromisoformat(f"{DAY}T09:15:00+05:30") + timedelta(minutes=minute)
    for expiry in (FRONT, NEXT):
        store.save_chain(at, _chain(symbol, expiry, minute))


# ── SQLite's page caches: one limit for all of them ──────────────────────────────────────────────────────────────

# A fresh interpreter per measurement: SQLite's counter is process-wide, so every connection other tests left behind would
# count (and a soft limit cannot take pages a connection is using). 12 live worker threads each read the whole store
# through a connection of their own (a fresh store object each, so no day memo answers instead of SQLite).
_MEASURE = """
import json, sys, threading
from concurrent.futures import ThreadPoolExecutor
from market_data import memory_budget
from market_data.snapshots import SnapshotStore
from shared import memory_trim

path, limit_mb = sys.argv[1], float(sys.argv[2])
memory_budget.limit_sqlite_heap(limit_mb)
pool, gate = ThreadPoolExecutor(max_workers=12), threading.Barrier(12)


def read(_):
    gate.wait(30)
    return len(SnapshotStore(path).chain_rows("NIFTY", days=["2026-11-18"]))
assert all(n > 0 for n in pool.map(read, range(12)))
print(json.dumps({"sqlite_mb": memory_trim.sqlite_mb()["sqlite_mb"], "limit": memory_budget.limit_sqlite_heap(limit_mb)}))
"""


def _measure(path, limit_mb: float) -> dict:
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path
    out = subprocess.run([sys.executable, "-c", _MEASURE, str(path), str(limit_mb)], capture_output=True, text=True,
                         check=True, timeout=300, cwd=Path(__file__).resolve().parents[2],
                         env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)})
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_sqlite_page_caches_of_many_threads_stay_inside_one_limit(tmp_path):
    store = SnapshotStore(tmp_path / "s.db")
    for m in range(240):
        _record(store, "NIFTY", m)
    free_run = _measure(tmp_path / "s.db", 0)          # no limit: how the service ran
    assert free_run["limit"] == 0 and free_run["sqlite_mb"] > 8.0, free_run      # 12 threads x a page cache of up to 2 MB
    limited = _measure(tmp_path / "s.db", 4.0)
    assert limited["limit"] == 4_000_000, limited
    assert limited["sqlite_mb"] <= 4.0 + 1.0 < free_run["sqlite_mb"], (limited, free_run)   # old code: no limit at all


def test_the_worker_pool_is_pinned_whatever_the_host_cpu_count():
    seen: set[str] = set()

    async def run():
        memory_budget.pin_worker_threads(4)
        gate = threading.Barrier(4)

        def work():
            seen.add(threading.current_thread().name)
            try:
                gate.wait(0.5)
            except threading.BrokenBarrierError:
                pass
        await asyncio.gather(*(asyncio.to_thread(work) for _ in range(40)))
    asyncio.run(run())
    assert 1 <= len(seen) <= 4 and all(n.startswith("market-data-worker") for n in seen), seen   # old: min(32, CPUs + 4)


def test_the_container_limit_is_read_from_the_cgroup_file(tmp_path):
    v2 = tmp_path / "memory.max"
    v2.write_text("671088640\n")
    assert memory_budget.container_limit_mb((str(v2),)) == 640.0
    v2.write_text("max\n")
    assert memory_budget.container_limit_mb((str(v2),)) is None
    v1 = tmp_path / "limit_in_bytes"
    v1.write_text("9223372036854771712\n")                # cgroup v1's 'no limit'
    assert memory_budget.container_limit_mb((str(v2), str(v1), str(tmp_path / "none"))) is None


def test_the_one_periodic_thread_hands_each_minutes_upkeep_to_the_event_loop(monkeypatch):
    """The upkeep (governor, history file) is not a second scheduler: the service's one periodic thread calls it after each trim."""
    ran = threading.Event()
    monkeypatch.setattr(memory_trim, "trim", lambda: {})

    def boom():
        ran.set()
        raise RuntimeError("follow-up failed")                  # never stops the thread
    stop = memory_trim.start_periodic(0.01, "test", after=boom)
    try:
        assert ran.wait(10)
    finally:
        stop.set()


def test_one_upkeep_step_converts_the_history_file_when_quiet_and_sheds_when_over_the_share(tmp_path):
    days = hd.HistoryDays(tmp_path / "h.sqlite3", max_memory_candles=1000, quiet=lambda _now: datetime(2026, 10, 1, 15, 30))
    for k in range(10):
        days._put((str(k), "minute", 0, datetime(2026, 10, 1).date()), _piece(100))
    state = {"sheds": 0, "last_shed": None, "released_mb": 0.0, "last_rss_mb": None, "limit_mb": None, "_at": None}
    saved = dict(memory_budget.GOVERNOR)
    memory_budget.GOVERNOR.update(state)
    try:
        asyncio.run(memory_budget.govern_once(_Data(days), None, rss=lambda: 600 * 1024, limit=lambda: 640.0, clock=lambda: 5.0))
        assert memory_budget.GOVERNOR["sheds"] == 1 and days._candles == 500
        assert days.disk.auto_vacuum == hd.INCREMENTAL_VACUUM       # the file's one-time step ran in the same pass
        asyncio.run(memory_budget.govern_once(_Data(days), None, rss=lambda: (_ for _ in ()).throw(OSError("no /proc")),
                                              limit=lambda: 640.0, clock=lambda: 9.0))   # a failing step raises nothing
    finally:
        memory_budget.GOVERNOR.clear()
        memory_budget.GOVERNOR.update(saved)


def test_the_budget_counts_the_sqlite_heap_and_the_health_answer_says_what_the_caps_do_not_see():
    plan = memory_budget.budget_mb()
    assert plan["sqlite_heap_mb"] == memory_budget.SQLITE_HEAP_MB
    assert plan["total_mb"] == round(plan["baseline_mb"] + plan["sqlite_heap_mb"] + sum(plan["caches"].values()), 1)

    class Data:
        kite = None
    report = memory_budget.report(Data(), None)
    assert {"process", "governor", "sqlite_heap_limit_mb"} <= set(report)
    assert set(report["governor"]) >= {"sheds", "last_shed", "released_mb", "limit_mb"}


# ── the governor ──────────────────────────────────────────────────────────────────────────────────────────────────

class _Data:
    def __init__(self, days: hd.HistoryDays):
        self.kite = type("K", (), {"candle_cache": days})()


def _piece(n: int) -> hd.Piece:
    candles = [[f"2026-10-01T09:{15 + i % 45:02d}:00+0530", 1, 2, 3, 4, 5] for i in range(n)]
    return hd.Piece(datetime(2026, 10, 1), datetime(2026, 10, 1, 23, 59, 59), datetime(2026, 10, 1, 23, 59, 59), 0.0, candles)


def test_the_history_cache_sheds_its_least_recently_used_bars_and_reads_them_back(tmp_path):
    days = hd.HistoryDays(tmp_path / "h.sqlite3", max_memory_candles=1000)
    for k in range(10):
        days._put((str(k), "minute", 0, datetime(2026, 10, 1).date()), _piece(100))
    assert days._candles == 1000
    released = days.shed(0.5)
    assert released == 500 and days._candles == 500 and len(days._pieces) == 5
    assert ("9", "minute", 0, datetime(2026, 10, 1).date()) in days._pieces          # the newest stay
    assert ("0", "minute", 0, datetime(2026, 10, 1).date()) not in days._pieces


def test_relieve_acts_only_at_the_share_of_the_limit_and_once_per_cooldown(tmp_path):
    days = hd.HistoryDays(tmp_path / "h.sqlite3", max_memory_candles=1000)
    for k in range(10):
        days._put((str(k), "minute", 0, datetime(2026, 10, 1).date()), _piece(100))
    store = SnapshotStore(tmp_path / "s.db")
    state = {"sheds": 0, "last_shed": None, "released_mb": 0.0, "last_rss_mb": None, "limit_mb": None, "_at": None}
    data = _Data(days)
    assert memory_budget.relieve(data, store, 400.0, 640.0, state, 0.0) is None and days._candles == 1000   # 62 %
    assert memory_budget.relieve(data, store, None, 640.0, state, 1.0) is None                      # unreadable: no guess
    assert memory_budget.relieve(data, store, 600.0, None, state, 1.0) is None                      # no limit known
    done = memory_budget.relieve(data, store, 520.0, 640.0, state, 2.0)                             # 81 %
    assert done and done["candles"] == 500 and state["sheds"] == 1 and days._candles == 500
    days._put(("x", "minute", 0, datetime(2026, 10, 1).date()), _piece(400))
    assert memory_budget.relieve(data, store, 530.0, 640.0, state, 60.0) is None                    # inside the cooldown
    assert memory_budget.relieve(data, store, 530.0, 640.0, state, 2.0 + memory_budget.SHED_COOLDOWN_S) is not None
    assert state["sheds"] == 2


def test_the_caches_stay_at_their_cut_size_while_memory_is_short_and_fill_again_when_it_is_not(tmp_path):
    days = hd.HistoryDays(tmp_path / "h.sqlite3", max_memory_candles=1000)
    key = lambda k: (str(k), "minute", 0, datetime(2026, 10, 1).date())   # noqa: E731
    for k in range(10):
        days._put(key(k), _piece(100))
    store = SnapshotStore(tmp_path / "s.db")
    state = {"sheds": 0, "last_shed": None, "released_mb": 0.0, "last_rss_mb": None, "limit_mb": None, "_at": None}
    data = _Data(days)
    memory_budget.relieve(data, store, 600.0, 640.0, state, 0.0)
    for k in range(10, 20):                                   # readers refill it at once (the hot set is read every minute)
        days._put(key(k), _piece(100))
    assert days._candles <= 500, "old: the readers' next minute put everything back"
    memory_budget.relieve(data, store, 500.0, 640.0, state, 400.0)    # 78 %: still short, nothing changes
    assert days.pressure_candles is not None
    memory_budget.relieve(data, store, 380.0, 640.0, state, 800.0)    # 59 %: the pressure is over
    assert days.pressure_candles is None and store.pressure_rows is None
    for k in range(20, 30):
        days._put(key(k), _piece(100))
    assert days._candles == 1000


def _session(tmp_path, governed: bool) -> tuple[float, dict, SnapshotStore]:
    """9 indexes, 90 recorded minutes, every history view read every minute; the measured resident set counts the rows
    the store holds at their measured weight plus 30 MB the caps do not see, against a 50 MB limit."""
    symbols = ["NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY", "BANKEX", "NIFTYNXT50", "SENSEX50", "NIFTYFPI"]
    store = SnapshotStore(tmp_path / "s.db", clock=lambda: datetime(2026, 11, 18, 15, 29, tzinfo=IST))
    data = _Data(hd.HistoryDays(tmp_path / "h.sqlite3"))
    state = {"sheds": 0, "last_shed": None, "released_mb": 0.0, "last_rss_mb": None, "limit_mb": None, "_at": None}

    def resident() -> float:
        return 30.0 + store._day_rows * memory_budget.BYTES_PER_ENTRY["snapshot_day_rows"] / 1e6
    peak = 0.0
    for minute in range(90):
        for symbol in symbols:
            _record(store, symbol, minute)
            history_api.buildup_timeline(store, symbol, 5, DAY, 5)     # holds every option row of the day, as the model does
        peak = max(peak, resident())
        if governed:
            memory_budget.relieve(data, store, resident(), 50.0, state, now=minute * 60.0)
            peak = max(peak, resident())
    return peak, state, store


def test_a_long_session_of_nine_indexes_stays_under_the_share_of_the_limit(tmp_path):
    """Old code: nothing lets go and the resident set climbs past the limit before the 90th minute; now it stays under
    the governor's share of it (plus one minute of growth), and a shed changes no answer."""
    (tmp_path / "free").mkdir()
    (tmp_path / "held").mkdir()
    peak_free, _, _ = _session(tmp_path / "free", governed=False)
    peak, state, store = _session(tmp_path / "held", governed=True)
    assert peak_free > 50.0, peak_free
    assert peak <= memory_budget.SHED_SHARE * 50.0 + 3.0 and peak < peak_free, (peak, peak_free)
    assert state["sheds"] >= 1 and state["released_mb"] > 0
    fresh = SnapshotStore(tmp_path / "held" / "s.db")
    assert (history_api.buildup_timeline(store, "SENSEX", 5, DAY, 5)["timeline"]
            == history_api.buildup_timeline(fresh, "SENSEX", 5, DAY, 5)["timeline"])
