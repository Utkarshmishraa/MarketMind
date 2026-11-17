"""The jump-risk store: jobs-state ``jump_risk/jump_risk.sqlite3`` (env JUMP_RISK_DB overrides). The after-close job
``jump_risk`` writes a whole run at once (the newest run replaces the rows); the ideas service opens it read-only.
Every connection goes through shared.observability.sqlite_pool (WAL + busy_timeout)."""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DB_ENV = "JUMP_RISK_DB"
SCHEMA = """
CREATE TABLE IF NOT EXISTS jump_risk_run (
    run_id INTEGER PRIMARY KEY, session TEXT NOT NULL, built_at TEXT NOT NULL, names INTEGER NOT NULL,
    measured INTEGER NOT NULL, not_enough INTEGER NOT NULL, settings_json TEXT NOT NULL, notes_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jump_risk_row (
    symbol TEXT PRIMARY KEY, segment TEXT NOT NULL, run_id INTEGER NOT NULL, state TEXT NOT NULL,
    jump_share_pct REAL, source TEXT NOT NULL, measured_json TEXT NOT NULL, model_json TEXT);
"""


def db_path() -> Path:
    value = os.environ.get(DB_ENV, "").strip()
    if value:
        return Path(value)
    state = os.environ.get("MIA_JOBS_STATE_DIR", "").strip()
    if state:
        return Path(state) / "jump_risk" / "jump_risk.sqlite3"
    from shared.data_dirs import BACKTEST_DATA_DIR
    return BACKTEST_DATA_DIR / "jump_risk" / "jump_risk.sqlite3"


class JumpRiskStore:
    def __init__(self, path: Path | str | None = None, *, read_only: bool = False):
        self.path = Path(path) if path else db_path()
        self.read_only = read_only
        self._ready = False

    def exists(self) -> bool:
        return self.path.is_file()

    @contextmanager
    def connect(self) -> Iterator:
        from shared.observability.sqlite_pool import pooled_connection
        with pooled_connection(self.path, busy_ms=500 if self.read_only else 30000) as conn:
            if self.read_only:   # the jobs-state copy: SELECT only, never a schema or a write
                conn.execute("PRAGMA query_only = ON")
                try:
                    yield conn
                finally:
                    conn.execute("PRAGMA query_only = OFF")   # the pooled connection is reused by this thread
                return
            if not self._ready:
                conn.executescript(SCHEMA)
                self._ready = True
            yield conn

    def put_run(self, *, session: str, built_at: str, rows: list[dict], settings: dict, notes: list[str]) -> int:
        """Store one whole run: the run row and every underlying's row (the previous run's rows are replaced)."""
        measured = sum(1 for r in rows if r["measured"].get("state") == "OK")
        with self.connect() as conn:
            cur = conn.execute("INSERT INTO jump_risk_run (session, built_at, names, measured, not_enough, settings_json,"
                               " notes_json) VALUES (?,?,?,?,?,?,?)",
                               (session, built_at, len(rows), measured, len(rows) - measured,
                                json.dumps(settings, sort_keys=True), json.dumps(notes)))
            run_id = int(cur.lastrowid)
            conn.execute("DELETE FROM jump_risk_row")
            conn.executemany("INSERT INTO jump_risk_row (symbol, segment, run_id, state, jump_share_pct, source,"
                             " measured_json, model_json) VALUES (?,?,?,?,?,?,?,?)",
                             [(r["symbol"], r["segment"], run_id, r["measured"].get("state", "OK"),
                               r["measured"].get("jump_share_pct"), r["source"], json.dumps(r["measured"], sort_keys=True),
                               json.dumps(r["model"], sort_keys=True) if r.get("model") else None) for r in rows])
            conn.execute("DELETE FROM jump_risk_run WHERE run_id < ?", (run_id - 30,))   # a short run history is kept
        return run_id

    def latest(self) -> dict | None:
        """{"run": {...}, "rows": [...]} of the newest run, or None when no run is stored."""
        with self.connect() as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jump_risk_run'").fetchone() is None:
                return None
            run = conn.execute("SELECT * FROM jump_risk_run ORDER BY run_id DESC LIMIT 1").fetchone()
            if run is None:
                return None
            rows = conn.execute("SELECT * FROM jump_risk_row WHERE run_id = ? ORDER BY symbol", (run["run_id"],)).fetchall()
        return {"run": {"session": run["session"], "built_at": run["built_at"], "names": run["names"],
                        "measured": run["measured"], "not_enough": run["not_enough"],
                        "settings": json.loads(run["settings_json"]), "notes": json.loads(run["notes_json"])},
                "rows": [{"symbol": r["symbol"], "segment": r["segment"], "source": r["source"],
                          "measured": json.loads(r["measured_json"]),
                          "model": json.loads(r["model_json"]) if r["model_json"] else None} for r in rows]}
