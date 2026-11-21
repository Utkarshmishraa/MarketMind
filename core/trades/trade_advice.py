"""T-1185 slice 1 (spec 8.6): a trade's ADVISORY levels are stored apart from its fill facts.

The rule levels, the levels at entry, the trailed stop, the trail state and the user's own plan are advice: they change
what core suggests, never what was filled or what the leg made. They live in ``personal_trade_advice``, one row per
version (a new version only when the advice changes), written next to every ``personal_positions`` save; every load
path merges the newest version back over the payload (``hydrate``: the table wins, a payload without a table row is
read as it is). T-1828: no reader outside the Tracker reads advice from the raw payload (the ideas router reads the
Tracker API; the server's broker reads are Kite; carry_repair and console_compare read fill facts only; the replay
archive and day snapshot copy this table next to the rows). The payload copy stops when PERSONAL_ADVICE_TABLE_ONLY is
on (``payload_of``; default off until proven live). Decision support only: nothing here places an order."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from shared.observability.packed_read import packed_tuples

ADVICE_KEYS = ("levels", "levels_at_entry", "current_stop", "trail_state", "user_plan")
TABLE_SQL = ("CREATE TABLE IF NOT EXISTS personal_trade_advice (position_id TEXT NOT NULL, version INTEGER NOT NULL, "
             "basis TEXT NOT NULL, derivation TEXT, inputs_json TEXT NOT NULL, advice_json TEXT NOT NULL, "
             "as_of TEXT NOT NULL, PRIMARY KEY (position_id, version))")
MIGRATED, TRACKER = "MIGRATED_FROM_PAYLOAD", "TRACKER"


def advice_of(pos: dict) -> dict[str, Any]:
    """The advisory part of a position payload (every key present, None when unset)."""
    return {k: pos.get(k) for k in ADVICE_KEYS}


def payload_of(pos: dict, table_only: bool) -> dict:
    """What ``personal_positions.payload`` stores: the whole position, or (``table_only``) its fill facts without the
    advice keys, which then live only in ``personal_trade_advice``."""
    return {k: v for k, v in pos.items() if k not in ADVICE_KEYS} if table_only else pos


def _dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False)


def _derivation(advice: dict) -> tuple[str | None, str]:
    """How the levels were made (method / config version) and the inputs that say so, from the advice itself."""
    levels = advice.get("levels") or {}
    method, version = levels.get("method"), levels.get("config_version")
    derivation = "/".join(str(v) for v in (method, version) if v) or None
    inputs = {"method": method, "config_version": version, "status": levels.get("status"),
              "user_plan": bool(advice.get("user_plan"))}
    return derivation, _dump(inputs)


def _latest(conn: sqlite3.Connection, position_id: str) -> tuple[int, str] | None:
    row = conn.execute("SELECT version, advice_json FROM personal_trade_advice WHERE position_id=? "
                       "ORDER BY version DESC LIMIT 1", (position_id,)).fetchone()
    return (int(row[0]), str(row[1])) if row else None


def record(conn: sqlite3.Connection, pos: dict, as_of: str, basis: str = TRACKER) -> bool:
    """Store the position's advice as a new version when it differs from the newest one; True when written."""
    advice = _dump(advice_of(pos))
    last = _latest(conn, pos["id"])
    if last and last[1] == advice:
        return False
    derivation, inputs = _derivation(advice_of(pos))
    conn.execute("INSERT INTO personal_trade_advice (position_id, version, basis, derivation, inputs_json, "
                 "advice_json, as_of) VALUES (?,?,?,?,?,?,?)",
                 (pos["id"], (last[0] if last else 0) + 1, basis, derivation, inputs, advice, as_of))
    return True


def hydrate(conn: sqlite3.Connection, payloads: list[dict]) -> list[dict]:
    """The payloads with each one's newest stored advice merged over its advice keys (the table wins; a position with
    no advice row keeps its payload's own keys, the legacy fallback). In place, and returned for chaining."""
    ids = sorted({p["id"] for p in payloads if isinstance(p, dict) and p.get("id")})
    latest: dict[str, dict] = {}
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ",".join("?" * len(chunk))
        for row in packed_tuples(   # T-4303: one SQLite step per chunk, not a turn per position
                conn,
                f"SELECT a.position_id, a.advice_json FROM personal_trade_advice a JOIN (SELECT position_id, "
                f"MAX(version) AS v FROM personal_trade_advice WHERE position_id IN ({marks}) GROUP BY position_id) m "
                f"ON a.position_id = m.position_id AND a.version = m.v", chunk):
            latest[str(row[0])] = json.loads(row[1])
    for pos in payloads:
        stored = latest.get(pos.get("id")) if isinstance(pos, dict) else None
        if stored is not None:
            pos.update({k: stored.get(k) for k in ADVICE_KEYS})
    return payloads


def migrate_payload_advice(conn: sqlite3.Connection) -> None:
    """Migration 3: the table, plus version 1 of every stored position's advice copied from its payload (the payload
    itself is untouched, so history stays exactly as it was)."""
    conn.execute(TABLE_SQL)
    rows = conn.execute("SELECT id, updated_at, payload FROM personal_positions").fetchall()
    for position_id, updated_at, payload in rows:
        pos = {**json.loads(payload), "id": position_id}
        record(conn, pos, updated_at or "", basis=MIGRATED)
