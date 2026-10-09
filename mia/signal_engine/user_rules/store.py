"""T-643: the shadow log of the user's rules, table ``user_rule_shadow`` owned by the signal engine.

Same database file and the same helper as the engine's own store (``state.connect_db``: WAL, busy_timeout=30000), but
its own table and connection: nothing of the existing ``signals`` / ``transitions`` tables is read or written. Rows are
idempotent by ``trigger_id`` = sha256(rule|symbol|candle open)[:16], so replaying a session after a restart cannot
duplicate a trigger; the outcome columns are updated in place. Rows are never deleted (evidence).
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Optional

from ..state import connect_db

TABLE = "user_rule_shadow"
_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    trigger_id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    rule_name TEXT NOT NULL,
    rule_hash TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    bar_open TEXT NOT NULL,
    bar_close TEXT NOT NULL,
    o REAL NOT NULL, h REAL NOT NULL, l REAL NOT NULL, c REAL NOT NULL,
    values_json TEXT NOT NULL,
    conditions_json TEXT NOT NULL,
    entry_reference TEXT NOT NULL,
    status TEXT NOT NULL,
    outcome_json TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'SHADOW',
    owner TEXT NOT NULL DEFAULT 'user',
    advisory INTEGER NOT NULL DEFAULT 1,
    label TEXT NOT NULL,
    data_label TEXT NOT NULL,
    late INTEGER NOT NULL DEFAULT 0,
    evaluated_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_{TABLE}_session ON {TABLE}(session, rule_id);
"""
OPEN_STATES = ("WAITING_ENTRY", "OPEN")


def _dump(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, default=str)


class ShadowStore:
    def __init__(self, path: "str | Path") -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._conn = connect_db(self.path)
        with self._lock:
            self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def insert(self, row: dict) -> bool:
        """Insert one trigger; False when ``trigger_id`` already exists (a replay)."""
        with self._lock:
            cur = self._conn.execute(
                f"INSERT OR IGNORE INTO {TABLE}(trigger_id,session,rule_id,rule_name,rule_hash,symbol,timeframe,bar_open,"
                "bar_close,o,h,l,c,values_json,conditions_json,entry_reference,status,outcome_json,mode,owner,advisory,"
                "label,data_label,late,evaluated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (row["trigger_id"], row["session"], row["rule_id"], row["rule_name"], row["rule_hash"], row["symbol"],
                 row["timeframe"], row["bar_open"], row["bar_close"], row["o"], row["h"], row["l"], row["c"],
                 _dump(row["values"]), _dump(row["conditions"]), row["entry_reference"], row["status"],
                 _dump(row["outcome"]), "SHADOW", "user", 1, row["label"], row["data_label"], int(bool(row["late"])),
                 row["evaluated_at"]))
            return cur.rowcount == 1

    def update_outcome(self, trigger_id: str, status: str, outcome: dict) -> None:
        with self._lock:
            self._conn.execute(
                f"UPDATE {TABLE} SET status=?, outcome_json=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE trigger_id=?", (status, _dump(outcome), trigger_id))

    def mark_incomplete_before(self, session: str) -> int:
        """Rows of earlier sessions still waiting/open: the session ended without their final bars (INCOMPLETE)."""
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE {TABLE} SET status='INCOMPLETE', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                f"WHERE session < ? AND status IN ({','.join('?' * len(OPEN_STATES))})", (session, *OPEN_STATES))
            return cur.rowcount

    def rows(self, session: Optional[str] = None, rule_id: Optional[str] = None, limit: int = 500) -> list[dict]:
        q, args = f"SELECT * FROM {TABLE} WHERE 1=1", []
        if session:
            q += " AND session=?"
            args.append(session)
        if rule_id:
            q += " AND rule_id=?"
            args.append(rule_id)
        q += " ORDER BY bar_close DESC, rule_id LIMIT ?"
        args.append(int(limit))
        with self._lock:
            found = self._conn.execute(q, args).fetchall()
        out = []
        for r in found:
            d = dict(r)
            for k in ("values", "conditions", "outcome"):
                d[k] = json.loads(d.pop(f"{k}_json"))
            d["advisory"] = bool(d["advisory"])
            d["late"] = bool(d["late"])
            out.append(d)
        return out

    def count(self) -> int:
        with self._lock:
            return int(self._conn.execute(f"SELECT COUNT(*) FROM {TABLE}").fetchone()[0])
