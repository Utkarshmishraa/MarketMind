"""Storage of the user's own strategies and their night research runs (T-1242 / T-1243). Owned by strategy_lab.

One SQLite file, ``<replay data root>/strategy_lab/user_strategies.sqlite3`` (env ``MIA_USER_STRATEGIES_DB``). It sits
beside the research data the jobs container replays and NOT in the signal engine's ``engine.sqlite3`` (where the
research ledger lives): the live engine never opens it. Writers, one per table:

* ``user_strategy_versions`` / ``user_strategy_state``: the decisions service (:8001) on a save / activate /
  deactivate from the Backtest page. Every save is a NEW immutable version (SQLite triggers refuse UPDATE and DELETE).
* ``user_strategy_runs``: the jobs container's night pass (``python -m strategy_lab.user_replay``), at most one run
  per strategy per night (UNIQUE), RESEARCH / USER, development split only.

Connections go through ``shared.observability.sqlite_pool`` (WAL + busy_timeout, the shared helper).
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shared.data_dirs import BACKTEST_DATA_DIR   # T-2519: the one list of the data folders
from shared.observability.sqlite_pool import pooled_connection

from strategy_lab.user_spec import LABEL, Bounds, UserSpecError, load_bounds, parse_spec

ENV = "MIA_USER_STRATEGIES_DB"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS user_strategy_versions (
    strategy_id TEXT NOT NULL, version INTEGER NOT NULL, name TEXT NOT NULL, spec_json TEXT NOT NULL,
    fingerprint TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (strategy_id, version)
);
CREATE TRIGGER IF NOT EXISTS user_strategy_versions_no_update BEFORE UPDATE ON user_strategy_versions
BEGIN SELECT RAISE(ABORT, 'user strategy versions are immutable: save a new version'); END;
CREATE TRIGGER IF NOT EXISTS user_strategy_versions_no_delete BEFORE DELETE ON user_strategy_versions
BEGIN SELECT RAISE(ABORT, 'user strategy versions are immutable: deactivate instead'); END;
CREATE TABLE IF NOT EXISTS user_strategy_state (
    strategy_id TEXT PRIMARY KEY, active INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_strategy_runs (
    run_id TEXT PRIMARY KEY, strategy_id TEXT NOT NULL, version INTEGER NOT NULL, fingerprint TEXT NOT NULL,
    night TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT NOT NULL, status TEXT NOT NULL,
    split TEXT NOT NULL, result_json TEXT NOT NULL, UNIQUE (strategy_id, night)
);
"""


class ActiveLimitError(ValueError):
    pass


def default_path() -> Path:
    override = os.getenv(ENV, "").strip()
    if override:
        return Path(override)
    root = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    base = Path(root) if root else BACKTEST_DATA_DIR
    return base / "strategy_lab" / "user_strategies.sqlite3"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class UserStrategyStore:
    def __init__(self, path: Path | str | None = None, bounds: Bounds | None = None):
        self.path = Path(path) if path else default_path()
        self.bounds = bounds
        self._ready = False

    def _b(self) -> Bounds:
        if self.bounds is None:
            self.bounds = load_bounds()
        return self.bounds

    def _exists(self) -> bool:
        """Reads never create the file (a GET never writes, T-442): no file = nothing saved yet."""
        return self.path.exists()

    def _connect(self):
        if not self._ready or not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with pooled_connection(self.path, busy_ms=30000, foreign_keys=False) as conn:
                conn.executescript(_SCHEMA)
            self._ready = True
        return pooled_connection(self.path, busy_ms=30000, foreign_keys=False)

    # ---------------------------------------------------------------- strategies (decisions service writes)

    def save(self, raw: Any, strategy_id: str | None = None) -> dict:
        """Validate and store a NEW version (a new strategy when ``strategy_id`` is None). Raises UserSpecError."""
        spec = parse_spec(raw, self._b())
        with self._connect() as conn:
            if strategy_id is None:
                strategy_id = "usr_" + secrets.token_hex(4)
                version = 1
            else:
                row = conn.execute("SELECT MAX(version) FROM user_strategy_versions WHERE strategy_id=?",
                                   (strategy_id,)).fetchone()
                if not row or row[0] is None:
                    raise KeyError(strategy_id)
                version = int(row[0]) + 1
            conn.execute("INSERT INTO user_strategy_versions VALUES (?,?,?,?,?,?)",
                         (strategy_id, version, spec.name, json.dumps(spec.to_dict(), sort_keys=True),
                          spec.fingerprint, _now()))
            conn.execute("INSERT OR IGNORE INTO user_strategy_state VALUES (?,0,?)", (strategy_id, _now()))
        return self.get(strategy_id)

    def set_active(self, strategy_id: str, active: bool) -> dict:
        if not self._exists():
            raise KeyError(strategy_id)
        with self._connect() as conn:
            known = conn.execute("SELECT active FROM user_strategy_state WHERE strategy_id=?",
                                 (strategy_id,)).fetchone()
            if known is None:
                raise KeyError(strategy_id)
            if active and not known[0]:
                count = conn.execute("SELECT COUNT(*) FROM user_strategy_state WHERE active=1").fetchone()[0]
                if count >= self._b().max_active:
                    raise ActiveLimitError(f"at most {self._b().max_active} strategies can be active; "
                                           "deactivate one first")
            conn.execute("UPDATE user_strategy_state SET active=?, updated_at=? WHERE strategy_id=?",
                         (1 if active else 0, _now(), strategy_id))
        return self.get(strategy_id)

    def get(self, strategy_id: str) -> dict:
        if not self._exists():
            raise KeyError(strategy_id)
        with self._connect() as conn:
            state = conn.execute("SELECT active, updated_at FROM user_strategy_state WHERE strategy_id=?",
                                 (strategy_id,)).fetchone()
            if state is None:
                raise KeyError(strategy_id)
            versions = conn.execute("SELECT version, name, spec_json, fingerprint, created_at FROM "
                                    "user_strategy_versions WHERE strategy_id=? ORDER BY version DESC",
                                    (strategy_id,)).fetchall()
        items = [{"version": v[0], "name": v[1], "spec": json.loads(v[2]), "fingerprint": v[3], "created_at": v[4]}
                 for v in versions]
        return {"strategy_id": strategy_id, "active": bool(state[0]), "updated_at": state[1],
                "latest": items[0], "versions": items, "label": LABEL}

    def list(self) -> list[dict]:
        if not self._exists():
            return []
        with self._connect() as conn:
            ids = [r[0] for r in conn.execute("SELECT strategy_id FROM user_strategy_state ORDER BY updated_at DESC")]
        return [self.get(i) for i in ids]

    def active(self) -> list[dict]:
        """The latest version of every active strategy (what the night pass replays)."""
        return [s for s in self.list() if s["active"]]

    # ---------------------------------------------------------------- runs (jobs container writes)

    def has_run(self, strategy_id: str, night: str) -> bool:
        if not self._exists():
            return False
        with self._connect() as conn:
            return conn.execute("SELECT 1 FROM user_strategy_runs WHERE strategy_id=? AND night=?",
                                (strategy_id, night)).fetchone() is not None

    def record_run(self, strategy_id: str, version: int, fingerprint: str, night: str, started_at: str,
                   status: str, result: dict) -> bool:
        """True when recorded; False when this strategy already has a run for this night (one per night)."""
        run_id = f"{strategy_id}-{night}"
        with self._connect() as conn:
            cur = conn.execute("INSERT OR IGNORE INTO user_strategy_runs VALUES (?,?,?,?,?,?,?,?,?,?)",
                               (run_id, strategy_id, version, fingerprint, night, started_at, _now(), status,
                                "DEVELOPMENT", json.dumps(result, sort_keys=True, default=str)))
            return cur.rowcount == 1

    def runs(self, strategy_id: str | None = None, limit: int = 50) -> list[dict]:
        sql = "SELECT * FROM user_strategy_runs"
        args: tuple = ()
        if strategy_id:
            sql, args = sql + " WHERE strategy_id=?", (strategy_id,)
        if not self._exists():
            return []
        with self._connect() as conn:
            rows = conn.execute(sql + " ORDER BY night DESC, strategy_id LIMIT ?", args + (int(limit),)).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["result"] = json.loads(item.pop("result_json") or "{}")
            item["label"] = LABEL
            out.append(item)
        return out


__all__ = ["UserStrategyStore", "ActiveLimitError", "UserSpecError", "default_path"]
