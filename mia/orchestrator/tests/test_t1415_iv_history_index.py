"""T-1415: the option guide's ATM-IV history read is an index seek per session, not a re-scan of the symbol's history.

On the 22 Oct copy of snapshots.db (13.6 k chain snapshots) the correlated MAX(captured_at) per day re-scanned every
snapshot of the symbol for each snapshot row: 318-442 ms per symbol. The snapshot store's chain_snapshots_symbol_day
index (symbol, substr(captured_at, 1, 10), captured_at) makes it ~1 ms. These tests fail on the old schema."""
import sqlite3

from insight_data.snapshots import SnapshotStore
from orchestrator import option_guide as og


def _store(tmp_path):
    with SnapshotStore(tmp_path / "snapshots.db").connect() as conn:   # T-2441: the store's pooled connection
        _seed(conn)
    return sqlite3.connect(tmp_path / "snapshots.db")


def _seed(conn):
    for day in ("2026-10-20", "2026-10-21"):
        for hhmm, iv in (("10:00", 99.0), ("15:29", 14.0)):
            cur = conn.execute("INSERT INTO chain_snapshots (captured_at, symbol, expiry, source, spot, atm) "
                               "VALUES (?,?,?,?,?,?)", (f"{day}T{hhmm}:00+05:30", "NIFTY", "2026-10-28", "KITE_LIVE",
                                                        25000, 25000))
            for side in ("CE", "PE"):
                conn.execute("INSERT INTO chain_rows (snapshot_id, strike, side, iv) VALUES (?,?,?,?)",
                             (cur.lastrowid, 25000, side, iv))


def test_snapshot_schema_has_the_day_index(tmp_path):
    conn = _store(tmp_path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='chain_snapshots'")}
    assert "chain_snapshots_symbol_day" in names


def test_atm_iv_plan_seeks_the_day_index_for_the_daily_max(tmp_path):
    conn = _store(tmp_path)
    plan = [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + og.ATM_IV_SQL, ("NIFTY", "2026-10-22"))]
    # the correlated subquery (alias x) is a seek on (symbol, day), not a walk over every snapshot of the symbol
    assert any("SEARCH x USING COVERING INDEX chain_snapshots_symbol_day (symbol=? AND <expr>=?)" in p for p in plan), plan
    assert not any(p.startswith("SCAN") and "chain_snapshots" in p for p in plan), plan
    conn.close()


def test_atm_iv_values_are_unchanged_with_the_index(tmp_path):
    _store(tmp_path).close()
    cfg = {"iv_history": {"db": str(tmp_path / "snapshots.db")}, "model": {"iv_min_pct": 1.0, "iv_max_pct": 300.0}}
    assert og.stored_atm_iv("NIFTY", "2026-10-22", cfg) == [14.0, 14.0]       # the last snapshot of each day only
    ro = sqlite3.connect(f"file:{(tmp_path / 'snapshots.db').as_posix()}?mode=ro", uri=True)
    assert ro.execute("SELECT COUNT(*) FROM chain_snapshots").fetchone()[0] == 4
    ro.close()
