"""T-2995 (oi/analytics BANKNIFTY p95 3.7 s in session). Old code: the OI timeline of a day was held per snapshot
version, but in session the version changes every recorded minute, so the first read of each minute summed every chain
row of the day again. Now new snapshots recorded after the held timeline's last point are summed alone and appended;
a backfill into the past (or any other change) is a full read. SIMULATED chains, no Kite."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pytest

from market_data import snapshots
from market_data.snapshots import SnapshotStore

DAY = "2026-11-05"
FRONT, NEXT = "2026-11-11", "2026-11-18"
OPEN = datetime.fromisoformat(f"{DAY}T09:15:00+05:30")


def _chain(expiry: str, minute: int) -> dict:
    def side(k):
        return {"lastPrice": 100.0 + k, "bidprice": 99.0, "askPrice": 101.0, "openInterest": 1000 + minute * 3 + k,
                "changeinOpenInterest": minute + k, "totalTradedVolume": 10.0, "impliedVolatility": 12.0}
    return {"symbol": "BANKNIFTY", "expiry": expiry, "source": "KITE_LIVE", "spot_price": 56000.0 + minute,
            "atm_strike": 56000.0, "timestamp": None, "pcr": 1.0 + minute / 100,
            "strikes": [{"strikePrice": 56000.0 + 100 * k, "CE": side(k), "PE": side(-k)} for k in range(-10, 11)]}


def _record(store: SnapshotStore, minute: int) -> None:
    for expiry in (FRONT, NEXT):
        store.save_chain(OPEN + timedelta(minutes=minute), _chain(expiry, minute))


@pytest.fixture()
def traced(monkeypatch):
    seen: list[tuple[str, tuple]] = []
    real = sqlite3.connect

    class Traced(sqlite3.Connection):
        def execute(self, sql, args=()):
            seen.append((sql, tuple(args)))
            return super().execute(sql, args)

    monkeypatch.setattr(snapshots.sqlite3, "connect", lambda *a, **k: real(*a, factory=Traced, **k))
    return seen


def _fresh(path, expiry=FRONT):
    return SnapshotStore(path).timeline("BANKNIFTY", DAY, expiry)


def _summed_from(seen) -> list[int]:
    """The ``id >`` bound of every timeline sum the store ran (0: the whole day)."""
    return [args[-1] if "s.id > ?" in sql else 0 for sql, args in seen if "SUM(CASE WHEN r.side='CE'" in sql]


def test_a_new_minute_is_summed_alone_and_appended(tmp_path, traced):
    path = tmp_path / "s.db"
    store = SnapshotStore(path)
    for m in range(30):
        _record(store, m)
    first = store.timeline("BANKNIFTY", DAY, FRONT)
    assert len(first) == 30 and _summed_from(traced) == [0]
    traced.clear()
    _record(store, 30)
    again = store.timeline("BANKNIFTY", DAY, FRONT)
    bound = _summed_from(traced)
    assert len(bound) == 1 and bound[0] > 0, "old: the whole day's chain rows were summed again"
    assert store.day_read_counts["extends"] == 1 and again[:30] == first
    assert again == _fresh(path)                         # the same answer as a full read
    assert {p["expiry"] for p in again} == {FRONT}


def test_a_backfilled_earlier_minute_or_no_expiry_is_a_full_read(tmp_path, traced):
    path = tmp_path / "s.db"
    store = SnapshotStore(path)
    for m in [*range(0, 10), *range(11, 20)]:
        _record(store, m)
    store.timeline("BANKNIFTY", DAY, FRONT)
    traced.clear()
    _record(store, 10)                                   # a later backfill of the missing minute
    filled = store.timeline("BANKNIFTY", DAY, FRONT)
    assert _summed_from(traced) == [0] and store.day_read_counts["extends"] == 0
    assert [p["time"] for p in filled] == [f"09:{15 + m:02d}" for m in range(20)] and filled == _fresh(path)
    store.timeline("BANKNIFTY", DAY)                     # no expiry: the day's front expiry, read in full
    _record(store, 20)
    traced.clear()
    whole = store.timeline("BANKNIFTY", DAY)
    assert _summed_from(traced) == [0] and whole == _fresh(path, None)


def test_the_held_timeline_is_never_changed_in_place(tmp_path):
    store = SnapshotStore(tmp_path / "s.db")
    for m in range(5):
        _record(store, m)
    held = store.timeline("BANKNIFTY", DAY, FRONT)
    _record(store, 5)
    newer = store.timeline("BANKNIFTY", DAY, FRONT)
    assert len(held) == 5 and len(newer) == 6 and newer is not held
