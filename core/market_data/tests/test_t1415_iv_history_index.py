"""T-1415: the option guide's ATM-IV history read is an index seek per session, not a re-scan of the symbol's history.

On the 22 Oct copy of snapshots.db (13.6 k chain snapshots) the correlated MAX(captured_at) per day re-scanned every
snapshot of the symbol for each snapshot row: 318-442 ms per symbol. The snapshot store's chain_snapshots_symbol_day
index (symbol, substr(captured_at, 1, 10), captured_at) makes it ~1 ms.

T-2982: the read moved from ideas/option_guide.py (which opened this file directly and had no mount for it in Docker,
so the live IV percentile was always empty) into the snapshot store, served by GET /api/snapshots/atm-iv-history."""
import sqlite3

from fastapi.testclient import TestClient

from market_data.snapshots import ATM_IV_SQL, SnapshotStore


def _seed(conn):
    for day in ("2026-10-20", "2026-10-21"):
        for hhmm, iv in (("10:00", 99.0), ("15:29", 14.0 if day == "2026-10-20" else 15.0)):
            cur = conn.execute("INSERT INTO chain_snapshots (captured_at, symbol, expiry, source, spot, atm) "
                               "VALUES (?,?,?,?,?,?)", (f"{day}T{hhmm}:00+05:30", "NIFTY", "2026-10-28", "KITE_LIVE",
                                                        25000, 25000))
            for side in ("CE", "PE"):
                conn.execute("INSERT INTO chain_rows (snapshot_id, strike, side, iv) VALUES (?,?,?,?)",
                             (cur.lastrowid, 25000, side, iv))


def _store(tmp_path) -> SnapshotStore:
    store = SnapshotStore(tmp_path / "snapshots.db")
    with store.connect() as conn:   # T-2441: the store's pooled connection
        _seed(conn)
    return store


def test_snapshot_schema_has_the_day_index(tmp_path):
    _store(tmp_path)
    conn = sqlite3.connect(tmp_path / "snapshots.db")
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='chain_snapshots'")}
    conn.close()
    assert "chain_snapshots_symbol_day" in names


def test_atm_iv_plan_seeks_the_day_index_for_the_daily_max(tmp_path):
    _store(tmp_path)
    conn = sqlite3.connect(tmp_path / "snapshots.db")
    plan = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + ATM_IV_SQL, ("NIFTY", "2026-10-22"))]
    conn.close()
    # the correlated subquery (alias x) is a seek on (symbol, day), not a walk over every snapshot of the symbol
    assert any("SEARCH x USING COVERING INDEX chain_snapshots_symbol_day (symbol=? AND <expr>=?)" in p for p in plan), plan
    assert not any(p.startswith("SCAN") and "chain_snapshots" in p for p in plan), plan


def test_atm_iv_history_is_the_last_snapshot_of_each_earlier_session(tmp_path):
    store = _store(tmp_path)
    assert store.atm_iv_history("nifty", "2026-10-22") == [("2026-10-20", 14.0), ("2026-10-21", 15.0)]
    assert store.atm_iv_history("NIFTY", "2026-10-21") == [("2026-10-20", 14.0)]     # sessions before the day only
    assert store.atm_iv_history("BANKNIFTY", "2026-10-22") == []


def test_t2982_market_data_serves_the_atm_iv_history_read_only(tmp_path):
    from market_data.api import create_app
    store = _store(tmp_path)
    with TestClient(create_app(store=store, record=False)) as client:
        body = client.get("/api/snapshots/atm-iv-history", params={"symbol": "nifty", "before": "2026-10-22"}).json()
        assert body["symbol"] == "NIFTY" and body["before"] == "2026-10-22"
        assert body["days"] == [{"day": "2026-10-20", "atm_iv": 14.0}, {"day": "2026-10-21", "atm_iv": 15.0}]
        assert client.get("/api/snapshots/atm-iv-history", params={"symbol": "NIFTY", "before": "22 Oct"}).status_code == 422
        assert client.get("/api/snapshots/atm-iv-history", params={"symbol": "bad symbol!", "before": "2026-10-22"}).status_code == 422
    ro = sqlite3.connect(f"file:{(tmp_path / 'snapshots.db').as_posix()}?mode=ro", uri=True)
    assert ro.execute("SELECT COUNT(*) FROM chain_snapshots").fetchone()[0] == 4
    ro.close()
