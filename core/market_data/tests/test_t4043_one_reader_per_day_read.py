"""T-4043 (cold reads, 19 Nov 2026 12:57 and 12:32): history views and signal decisions of SENSEX, NIFTYFPI, BANKEX and
the rest answered in 7-8 s (21 s at 12:32) and all finished within half a second of each other, each with the log line
'Database snapshots.db was slow ... working 1.1 s, waiting 7 s'.

Root cause: the Options page asks for the same few indexes together (a build-up timeline and a price-vs-positions read, each
with and without the trade date, the decision, the model) and every request read the same day of option rows from SQLite
on a worker thread of its own at the same moment: N identical reads of ~30,000 rows at once, on a container that has 1.5
cores, so each took N times as long. Now the threads that ask for a key being read wait for that one read and are answered
from what it held. Synthetic SIMULATED chains, fixed clock, no Kite.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta

from market_data.options import IST
from market_data.snapshots import SnapshotStore

DAY = "2026-11-18"
FRONT, NEXT = "2026-11-24", "2026-12-01"
NOW = datetime(2026, 11, 18, 15, 29, 30, tzinfo=IST)
MINUTES = 20


def _chain(symbol: str, expiry: str, minute: int) -> dict:
    def side(k):
        return {"lastPrice": 100.0 + minute + k, "bidprice": 99.0, "askPrice": 101.0, "openInterest": 1000 + 7 * minute + k,
                "changeinOpenInterest": minute, "totalTradedVolume": 10.0 * minute, "impliedVolatility": 12.0}
    return {"symbol": symbol, "expiry": expiry, "source": "KITE_LIVE", "spot_price": 25000.0 + minute, "atm_strike": 25000.0,
            "timestamp": None, "strikes": [{"strikePrice": 25000.0 + 50 * k, "CE": side(k), "PE": side(-k)} for k in range(-10, 11)]}


def _store(path) -> SnapshotStore:
    store = SnapshotStore(path, clock=lambda: NOW)
    for m in range(MINUTES):
        at = datetime.fromisoformat(f"{DAY}T09:15:00+05:30") + timedelta(minutes=m)
        for expiry in (FRONT, NEXT):
            store.save_chain(at, _chain("NIFTY", expiry, m))
    return store


def test_threads_asking_for_the_same_day_at_once_share_one_read(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    _store(path)
    real = SnapshotStore._select_rows
    began, release, reads = threading.Event(), threading.Event(), []

    def slow(conn, symbol, ids, days, expiry, strikes, after=None, **kwargs):
        reads.append(1)
        began.set()
        release.wait(30)                                    # the one reader stays inside its read until the others have asked
        return real(conn, symbol, ids, days, expiry, strikes, after, **kwargs)
    monkeypatch.setattr(SnapshotStore, "_select_rows", staticmethod(slow))
    fresh = SnapshotStore(path, clock=lambda: NOW)
    answers: list = []

    def ask():
        answers.append(fresh.chain_rows("NIFTY", days=[DAY], expiry=FRONT))
    threads = [threading.Thread(target=ask) for _ in range(6)]
    threads[0].start()
    assert began.wait(30)
    for t in threads[1:]:
        t.start()
    pause = threading.Event()
    for _ in range(5_000):                                   # until the five have found the read in flight
        if fresh.day_read_counts.get("coalesced", 0) == 5:
            break
        pause.wait(0.002)
    release.set()
    for t in threads:
        t.join(30)
    assert len(reads) == 1, f"old: every thread read the day ({len(reads)})"
    assert len(answers) == 6 and all(a == answers[0] and len(a) == MINUTES for a in answers)
    assert fresh.day_read_counts["coalesced"] == 5 and fresh.day_read_counts["reads"] == 1
    assert fresh._flights == {}


def test_a_failed_read_frees_the_key_for_the_next_reader(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    _store(path)
    real = SnapshotStore._select_rows
    calls = []

    def flaky(conn, symbol, ids, days, expiry, strikes, after=None, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("disk read failed")
        return real(conn, symbol, ids, days, expiry, strikes, after, **kwargs)
    monkeypatch.setattr(SnapshotStore, "_select_rows", staticmethod(flaky))
    store = SnapshotStore(path, clock=lambda: NOW)
    try:
        store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)
    except RuntimeError:
        pass
    assert store._flights == {}                              # the key is not left 'in flight' for ever
    assert len(store.chain_rows("NIFTY", days=[DAY], expiry=FRONT)) == MINUTES
