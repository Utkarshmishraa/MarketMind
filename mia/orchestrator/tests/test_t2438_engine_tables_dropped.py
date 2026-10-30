"""T-2438 (owner 30 Oct 2026: "drop them"): the retired NIFTY engine's tables (T-2144) are dropped at schema setup;
the recorded decisions table stays."""
import sqlite3

from orchestrator.storage import RETIRED_ENGINE_TABLES, Repository


def _tables(path) -> set[str]:
    with sqlite3.connect(path) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_t2438_initialize_drops_the_retired_engine_tables_and_keeps_decisions(tmp_path):
    path = tmp_path / "orchestrator.sqlite3"
    with sqlite3.connect(path) as conn:   # a live database as the engine left it
        for table in RETIRED_ENGINE_TABLES:
            conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, payload_json TEXT)")
            conn.execute(f"INSERT INTO {table} (payload_json) VALUES ('{{}}')")
    repo = Repository(path)
    repo.initialize()
    tables = _tables(path)
    assert not tables & set(RETIRED_ENGINE_TABLES)
    assert {"decisions", "nifty_contexts", "regime_snapshots"} <= tables
    repo.initialize()   # a second start finds nothing to drop
    assert not _tables(path) & set(RETIRED_ENGINE_TABLES)
