"""T-1415: the snapshot store creates chain_snapshots_symbol_day on a new database and keeps it on a database that goes
through the expiry-key migration (which rebuilds chain_snapshots and would drop an index made before it)."""
import sqlite3

from insight_data.snapshots import SnapshotStore

INDEX = "chain_snapshots_symbol_day"


def _indexes(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='chain_snapshots'")}


def test_new_database_gets_the_day_index(tmp_path):
    with SnapshotStore(tmp_path / "snapshots.db").connect() as conn:
        assert INDEX in _indexes(conn)
        plan = " | ".join(r[3] for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT MAX(captured_at) FROM chain_snapshots WHERE symbol = ? AND substr(captured_at, 1, 10) = ?",
            ("NIFTY", "2026-10-22")))
    assert INDEX in plan, plan


def test_legacy_key_migration_keeps_the_day_index_and_rows(tmp_path):
    path = tmp_path / "snapshots.db"
    legacy = sqlite3.connect(path)
    legacy.executescript("""
        CREATE TABLE chain_snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, captured_at TEXT NOT NULL, quote_time TEXT,
            symbol TEXT NOT NULL, expiry TEXT NOT NULL, source TEXT NOT NULL, spot REAL, atm REAL, pcr REAL,
            pcr_atm_5 REAL, max_pain REAL, total_ce_oi INTEGER, total_pe_oi INTEGER, UNIQUE(symbol, captured_at));
        CREATE TABLE chain_rows (snapshot_id INTEGER NOT NULL REFERENCES chain_snapshots(id) ON DELETE CASCADE,
            strike REAL NOT NULL, side TEXT NOT NULL, ltp REAL, bid REAL, ask REAL, oi INTEGER, oi_change INTEGER,
            volume REAL, iv REAL, PRIMARY KEY (snapshot_id, strike, side));
        INSERT INTO chain_snapshots (captured_at, symbol, expiry, source) VALUES ('2026-10-21T15:29:00+05:30', 'NIFTY',
            '2026-10-28', 'KITE_LIVE');
    """)
    legacy.close()
    with SnapshotStore(path).connect() as conn:
        assert INDEX in _indexes(conn)
        assert conn.execute("SELECT COUNT(*) FROM chain_snapshots").fetchone()[0] == 1
