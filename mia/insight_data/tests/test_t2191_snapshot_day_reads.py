"""T-2191 / T-1965 / T-2202 / T-1973 (live 29 Oct 2026: confluence p95 1.8 s, atm-signals p95 4.4 s in session).

Root cause (code + a synthetic 3-day store): every signal model computation (signals.compute; once per chain build per
symbol and strike range, every ~30 s in session since T-1954) re-read the warm-up days' option series from SQLite and
rebuilt them as dicts, although a completed day cannot change: two thirds of every computation's rows by the close. A
day's read is now held keyed on that day's snapshot version (count, newest id). These tests fail on the old code, which
read the earlier days' chain_rows on every computation. Every chain is SIMULATED; no Kite; fixed clock.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pytest

from insight_data import signals as sg
from insight_data import snapshots
from insight_data.options import IST
from insight_data.snapshots import SnapshotStore

DAYS = ("2026-10-27", "2026-10-28", "2026-10-29")
NOW = datetime(2026, 10, 29, 15, 29, 30, tzinfo=IST)


def _chain(expiry: str, minute: int) -> dict:
    def side():
        return {"lastPrice": 100.0 + minute % 7, "bidprice": 99.0, "askPrice": 101.0, "openInterest": 1000 + minute,
                "changeinOpenInterest": minute, "totalTradedVolume": 10.0 * minute, "impliedVolatility": 12.0}
    return {"symbol": "NIFTY", "expiry": expiry, "source": "KITE_LIVE", "spot_price": 25000.0 + minute % 30,
            "atm_strike": 25000.0, "timestamp": None,
            "strikes": [{"strikePrice": 25000.0 + 50 * k, "CE": side(), "PE": side()} for k in range(-6, 7)]}


def _seed(store: SnapshotStore, minutes: int = 40) -> None:
    for day in DAYS:
        base = datetime.fromisoformat(f"{day}T09:15:00+05:30")
        for m in range(minutes):
            store.save_chain(base + timedelta(minutes=m), _chain("2026-11-04", m))


@pytest.fixture()
def traced(monkeypatch):
    """Every SQL statement the store runs, with its arguments."""
    seen: list[tuple[str, tuple]] = []
    real = sqlite3.connect

    class Traced(sqlite3.Connection):
        def execute(self, sql, args=()):
            seen.append((sql, tuple(args)))
            return super().execute(sql, args)

    monkeypatch.setattr(snapshots.sqlite3, "connect", lambda *a, **k: real(*a, factory=Traced, **k))
    return seen


def _row_reads_of(seen, day: str) -> int:
    return sum(1 for sql, args in seen if "FROM chain_rows" in sql and any(str(a).startswith(day) for a in args))


def test_an_unchanged_earlier_day_is_read_once_across_computations(tmp_path, traced):
    store = SnapshotStore(tmp_path / "s.db")
    _seed(store)
    cfg = sg.load_config()
    traced.clear()
    sg.compute(store, "NIFTY", cfg, now=NOW, show_steps=2)
    first = _row_reads_of(traced, "2026-10-27")
    assert first >= 1
    store.save_chain(datetime.fromisoformat("2026-10-29T09:55:00+05:30"), _chain("2026-11-04", 41))   # a new minute today
    traced.clear()
    sg.compute(store, "NIFTY", cfg, now=NOW, show_steps=2)
    assert _row_reads_of(traced, "2026-10-27") == 0, "old: the warm-up days' rows were read again on every computation"
    assert _row_reads_of(traced, "2026-10-29") >= 1    # today changed: read again


def test_held_day_reads_give_the_same_model_as_a_fresh_store(tmp_path):
    path = tmp_path / "s.db"
    store = SnapshotStore(path)
    _seed(store)
    cfg = sg.load_config()
    for show in (2, 5):
        sg.compute(store, "NIFTY", cfg, now=NOW, show_steps=show)           # fills the held reads
    store.save_chain(datetime.fromisoformat("2026-10-29T09:55:00+05:30"), _chain("2026-11-04", 41))
    for show in (2, 5):
        held = sg.compute(store, "NIFTY", cfg, now=NOW, show_steps=show)
        fresh = sg.compute(SnapshotStore(path), "NIFTY", cfg, now=NOW, show_steps=show)
        assert held == fresh
    assert store.chain_headers("NIFTY", list(DAYS)) == SnapshotStore(path).chain_headers("NIFTY", list(reversed(DAYS)))


def test_a_restored_or_pruned_day_is_read_again(tmp_path):
    store = SnapshotStore(tmp_path / "s.db")
    _seed(store, minutes=5)
    before = store.chain_rows("NIFTY", days=["2026-10-27"], expiry="2026-11-04")
    store.save_chain(datetime.fromisoformat("2026-10-27T15:00:00+05:30"), _chain("2026-11-04", 3))   # e.g. a restore
    after = store.chain_rows("NIFTY", days=["2026-10-27"], expiry="2026-11-04")
    assert len(after) == len(before) + 1
    with store.connect() as conn:
        conn.execute("DELETE FROM chain_snapshots WHERE captured_at < '2026-10-28'")
    assert store.chain_rows("NIFTY", days=["2026-10-27"], expiry="2026-11-04") == {}
    assert store.chain_headers("NIFTY", ["2026-10-27"]) == []


def test_held_rows_stay_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshots, "DAY_READ_MAX_ROWS", 60)
    store = SnapshotStore(tmp_path / "s.db")
    _seed(store, minutes=3)                     # 3 snapshots x 13 strikes x 2 sides = 78 rows per day: never held
    store.chain_rows("NIFTY", days=["2026-10-27"], expiry="2026-11-04")
    store.chain_rows("NIFTY", days=["2026-10-27"], expiry="2026-11-04", strikes=(24950.0, 25050.0))   # 18 rows: held
    assert store._day_rows <= 60 and len(store._day_reads) == 1


def test_oi_timeline_is_summed_once_per_recorded_minute(tmp_path, traced):
    """T-2187 (OI analytics p95 2.0 s): every read summed the day's chain rows again; old code fails the count."""
    path = tmp_path / "s.db"
    store = SnapshotStore(path)
    _seed(store)
    first = store.timeline("NIFTY", "2026-10-29")
    traced.clear()
    assert store.timeline("NIFTY", "2026-10-29") == first
    assert not [sql for sql, _ in traced if "FROM chain_snapshots s LEFT JOIN chain_rows" in sql], \
        "old: the day's rows were summed again on every read"
    store.save_chain(datetime.fromisoformat("2026-10-29T09:55:00+05:30"), _chain("2026-11-04", 41))
    after = store.timeline("NIFTY", "2026-10-29")
    assert len(after) == len(first) + 1 and after == SnapshotStore(path).timeline("NIFTY", "2026-10-29", None)
    assert store.timeline("NIFTY", "2026-10-29", "2026-11-04") == after
