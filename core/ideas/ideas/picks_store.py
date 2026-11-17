"""Today's picks: persistence (SQLite in the ideas database through the idea store's connect(): WAL + busy_timeout,
idempotent CREATE IF NOT EXISTS, nothing is ever deleted). Split out of picks.py (17 Nov 2026, one role per module)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ideas import clock as clk
from ideas.ideas.picks_rows import new_state


_SCHEMA = """
CREATE TABLE IF NOT EXISTS picks_rows (
  session TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
  listed TEXT NOT NULL, slot INTEGER, status TEXT NOT NULL, score REAL,
  triggered_at TEXT, triggered_price REAL, outcome_result TEXT, outcome_r REAL, idea_id TEXT,
  row_json TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY (session, symbol, side));
CREATE TABLE IF NOT EXISTS picks_events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
  at TEXT NOT NULL, event TEXT NOT NULL, price REAL, detail TEXT);
CREATE INDEX IF NOT EXISTS picks_events_session ON picks_events(session, event_id);
CREATE TABLE IF NOT EXISTS picks_sessions (
  session TEXT PRIMARY KEY, formed_at TEXT, done_slots_json TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


# --------------------------------------------------------------------------------------------- persistence
class PicksStore:
    """SQLite persistence in the orchestrator database through the idea store's connect() (WAL + busy_timeout)."""

    STAMP_TTL_S = 300   # T-458: the code/config stamp is recomputed at most every 5 minutes (it hashes config files)

    def __init__(self, live) -> None:
        self.live = live
        self._stamp: tuple[float, dict] | None = None

    def initialize(self) -> None:
        with self.live.connect() as conn:
            conn.executescript(_SCHEMA)
            for table in ("picks_rows", "picks_events"):   # T-458 (audit P-001, T-365): additive provenance columns
                columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                for name in ("code_commit", "config_id"):
                    if name not in columns:
                        try:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} TEXT")
                        except Exception as exc:   # another process added it between the check and the ALTER
                            if "duplicate column" not in str(exc).lower():
                                raise

    def provenance(self) -> dict:
        """The code/config that wrote the row LAST (an update re-stamps it); never raises."""
        now = clk.monotonic()
        if self._stamp is None or now - self._stamp[0] > self.STAMP_TTL_S:
            try:
                from shared.observability import provenance
                self._stamp = (now, provenance.stamp("PICKS"))
            except Exception:  # noqa: BLE001 - a missing stamp must never stop a save
                self._stamp = (now, {"code_commit": "unknown", "config_id": "unknown"})
        return self._stamp[1]

    def load(self, session: str) -> dict:
        state = new_state(session)
        import sqlite3
        try:
            return self._load(state, session)
        except sqlite3.OperationalError as exc:   # T-948: tables are made at startup; none yet = nothing stored
            if "no such table" not in str(exc):
                raise
            return state

    def _load(self, state: dict, session: str) -> dict:
        with self.live.connect() as conn:
            meta = conn.execute("SELECT formed_at, done_slots_json FROM picks_sessions WHERE session=?", (session,)).fetchone()
            if meta:
                state["formed_at"], state["done_slots"] = meta["formed_at"], json.loads(meta["done_slots_json"])
            for r in conn.execute("SELECT row_json FROM picks_rows WHERE session=?", (session,)):
                row = json.loads(r["row_json"])
                state["rows"][row["key"]] = row
            events = conn.execute("SELECT at, symbol, side, event, price, detail FROM picks_events WHERE session=? "
                                  "ORDER BY event_id DESC LIMIT 200", (session,)).fetchall()
        state["events"] = [{"time": e["at"], "symbol": e["symbol"], "side": e["side"], "event": e["event"],
                            "price": e["price"], "detail": e["detail"]} for e in reversed(events)]
        return state

    def save(self, state: dict, now: datetime) -> None:
        stamp = now.astimezone(timezone.utc).isoformat()
        prov = self.provenance()
        commit, config_id = prov.get("code_commit"), prov.get("config_id")
        with self.live.connect() as conn:
            conn.execute("INSERT INTO picks_sessions(session, formed_at, done_slots_json, updated_at) VALUES (?,?,?,?) "
                         "ON CONFLICT(session) DO UPDATE SET formed_at=excluded.formed_at, "
                         "done_slots_json=excluded.done_slots_json, updated_at=excluded.updated_at",
                         (state["session"], state["formed_at"], json.dumps(state["done_slots"]), stamp))
            for row in state["rows"].values():
                stored = {k: v for k, v in row.items() if not k.startswith("_")}
                out = row.get("outcome") or {}
                conn.execute(
                    "INSERT INTO picks_rows(session, symbol, side, listed, slot, status, score, triggered_at, triggered_price,"
                    " outcome_result, outcome_r, idea_id, row_json, updated_at, code_commit, config_id)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(session, symbol, side) DO UPDATE SET listed=excluded.listed, slot=excluded.slot,"
                    " status=excluded.status, score=excluded.score, triggered_at=excluded.triggered_at,"
                    " triggered_price=excluded.triggered_price, outcome_result=excluded.outcome_result,"
                    " outcome_r=excluded.outcome_r, idea_id=excluded.idea_id, row_json=excluded.row_json,"
                    " updated_at=excluded.updated_at, code_commit=excluded.code_commit, config_id=excluded.config_id",
                    (state["session"], row["symbol"], row["side"], row["listed"], row["slot"], row["status"], row["score"],
                     row["triggered_at"], row["triggered_price"], out.get("result"), out.get("r"), row["idea_id"],
                     json.dumps(stored, default=str), stamp, commit, config_id))
            for e in state.get("new_events") or []:
                conn.execute("INSERT INTO picks_events(session, symbol, side, at, event, price, detail, code_commit, config_id)"
                             " VALUES (?,?,?,?,?,?,?,?,?)",
                             (state["session"], e["symbol"], e["side"], e["time"], e["event"], e["price"], e["detail"],
                              commit, config_id))
        state["new_events"] = []
