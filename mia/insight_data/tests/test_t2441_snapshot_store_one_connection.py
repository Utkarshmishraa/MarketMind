"""T-2441 (30 Oct 2026 12:00 IST: the hourly in-session safety copy produced a torn copy of snapshots.db, "invalid page
number"; the live database was fine). Root cause in the store: every SnapshotStore operation opened its own sqlite3
connection, re-ran the schema work and left the connection to the garbage collector, so the -wal/-shm files appeared
and vanished with each operation (SQLite deletes them when the last connection closes) and the safety copy, finding
none on its read-only mount, read the main file immutable while market-data checkpointed into it. The store now uses the
shared pooled connection (market_observability.sqlite_pool) and makes its schema once per database file. These tests
fail on the old code. Every chain is SIMULATED; no Kite."""
from __future__ import annotations

import gc
import sqlite3
from datetime import datetime, timedelta

import pytest

from insight_data import snapshots
from insight_data.options import IST
from insight_data.snapshots import SnapshotStore

MINUTE = datetime(2026, 10, 30, 11, 59, tzinfo=IST)
DAY = MINUTE.date().isoformat()


def _chain(minute: int) -> dict:
    def side():
        return {"lastPrice": 100.0 + minute, "bidprice": 99.0, "askPrice": 101.0, "openInterest": 1000 + minute,
                "changeinOpenInterest": minute, "totalTradedVolume": 10.0, "impliedVolatility": 12.0}
    return {"symbol": "NIFTY", "expiry": "2026-11-04", "source": "KITE_LIVE", "spot_price": 25000.0,
            "atm_strike": 25000.0, "timestamp": None,
            "strikes": [{"strikePrice": 25000.0 + 50 * k, "CE": side(), "PE": side()} for k in range(-2, 3)]}


@pytest.fixture()
def schema_runs(monkeypatch):
    """How many times the store's schema script ran (every connection opened during the test is traced)."""
    runs = []
    real = sqlite3.connect

    class Traced(sqlite3.Connection):
        def executescript(self, script):
            if script == snapshots.SCHEMA:
                runs.append(script)
            return super().executescript(script)

    monkeypatch.setattr(snapshots.sqlite3, "connect", lambda *a, **k: real(*a, factory=Traced, **k))
    return runs


def _operate(store: SnapshotStore) -> None:
    for m in range(3):
        store.save_chain(MINUTE + timedelta(minutes=m), _chain(m))
        store.save_indices(MINUTE + timedelta(minutes=m), {"indices": [{"symbol": "NIFTY 50", "last": 25000.0}]})
    store.record_gaps([MINUTE - timedelta(minutes=1)], "market-data restarted")
    assert store.day_counts(DAY)["chain_snapshots"] == {"NIFTY": 3}
    assert store.gaps(DAY)[0]["reason"] == "market-data restarted"
    assert store.last_recorded(DAY) == MINUTE + timedelta(minutes=2)
    assert len(store.timeline("NIFTY", DAY)) == 3
    assert store.chain_versions(["NIFTY"])["NIFTY"][1] == 3
    assert store.recorded_days("NIFTY") == [DAY]
    assert len(store.chain_headers("NIFTY", [DAY])) == 3
    assert store.summary(DAY)["symbols"]["NIFTY"]["snapshots"] == 3


def test_the_wal_stays_across_operations_while_the_service_runs(tmp_path):
    path = tmp_path / "snapshots.db"
    store = SnapshotStore(path)
    _operate(store)
    gc.collect()   # the old code's per-operation connections were closed here at the latest: -wal/-shm deleted
    wal, shm = path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")
    assert wal.exists() and shm.exists(), "the WAL must live as long as the store's connection, not per operation"
    with store.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    store.save_chain(MINUTE + timedelta(minutes=5), _chain(5))
    gc.collect()
    assert wal.exists() and shm.exists()


def test_the_schema_work_runs_once_per_database_not_per_operation(tmp_path, schema_runs):
    store = SnapshotStore(tmp_path / "snapshots.db")
    _operate(store)
    assert len(schema_runs) == 1


def test_a_replaced_database_file_gets_its_schema_again(tmp_path):
    path = tmp_path / "snapshots.db"
    store = SnapshotStore(path)
    store.save_chain(MINUTE, _chain(0))
    path.unlink()
    for side in ("-wal", "-shm"):
        path.with_name(path.name + side).unlink(missing_ok=True)
    assert store.save_chain(MINUTE, _chain(0)) is True        # a new empty file: tables made again, the minute recorded
    assert store.day_counts(DAY)["chain_snapshots"] == {"NIFTY": 1}


def test_checkouts_keep_foreign_keys_on_and_plain_tuple_rows(tmp_path):
    store = SnapshotStore(tmp_path / "snapshots.db")
    store.save_chain(MINUTE, _chain(0))
    with store.connect() as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1      # chain_rows ON DELETE CASCADE (prune)
        row = conn.execute("SELECT symbol, expiry FROM chain_snapshots").fetchone()
        assert row == ("NIFTY", "2026-11-04") and type(row) is tuple
        conn.execute("DELETE FROM chain_snapshots")
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM chain_rows").fetchone()[0] == 0   # cascaded


def test_an_error_inside_a_block_rolls_back(tmp_path):
    store = SnapshotStore(tmp_path / "snapshots.db")
    with pytest.raises(RuntimeError):
        with store.connect() as conn:
            conn.execute("INSERT INTO snapshot_gaps VALUES ('2026-10-30T10:00:00+05:30', 'x')")
            raise RuntimeError("boom")
    assert store.gaps(DAY) == []
