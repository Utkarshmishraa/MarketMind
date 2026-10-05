"""Approval inbox: every outbound notification stops here until a person approves it.

Live items live in the Orchestrator database; TEST / HISTORICAL REPLAY items live in the replay
database. Approval records a decision; forwarding to the notifier is a separate central switch.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

STATUSES = ("PENDING_APPROVAL", "APPROVED", "REJECTED", "HELD_BACKTEST", "INFO_ONLY")
# T-225 Batch 3 (risk.yaml backtest_gate.mode: enforce only): HELD_BACKTEST = an idea event the backtest gate held
# before approval (listed with its reason, never pending, not approvable unless backtest_gate.allow_override);
# INFO_ONLY = the NIFTY 09:30 index plan under backtest_gate.index_plan: info_only (shown, never approvable).
# Neither is counted as pending. With the committed config (mode: shadow) no row ever gets either status.
HELD_BACKTEST, INFO_ONLY = "HELD_BACKTEST", "INFO_ONLY"
SEGMENTS = ("STOCK", "FNO")
FNO_CATEGORIES = {"OPTION_IDEA", "WATCHLIST", "INDEX_PLAN"}


def segment_of(category: str, payload: dict | None = None) -> str:
    """STOCK for cash-equity ideas, FNO for options, index plans and Orchestrator/Tracker F&O trades."""
    if category == "STOCK_IDEA":
        return "STOCK"
    if category in ("TRADE", "PERSONAL_TRADE") and (payload or {}).get("kind") == "EQUITY":
        return "STOCK"
    return "FNO"


def forwarding_enabled() -> bool:
    return os.getenv("NOTIFICATION_FORWARDING_ENABLED", "false").strip().lower() in {"1", "true", "yes"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False, default=str)


class Inbox:
    def __init__(self, database_path: Path, test: bool = False) -> None:
        self.database_path, self.test = Path(database_path), test

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS notification_inbox (
                event_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, event_at TEXT, source TEXT NOT NULL,
                category TEXT NOT NULL, symbol TEXT, test INTEGER NOT NULL, title TEXT NOT NULL,
                message TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL,
                decided_at TEXT, decision_note TEXT, forwarded_at TEXT, forward_status TEXT)""")
            conn.execute("CREATE INDEX IF NOT EXISTS inbox_status ON notification_inbox(status, received_at)")
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(notification_inbox)")}
            if "segment" not in columns:
                conn.execute("ALTER TABLE notification_inbox ADD COLUMN segment TEXT")
            for event_id, category, body in conn.execute("SELECT event_id, category, payload_json FROM notification_inbox"
                                                          " WHERE segment IS NULL").fetchall():
                conn.execute("UPDATE notification_inbox SET segment=? WHERE event_id=?",
                             (segment_of(category, json.loads(body)), event_id))

    def accept(self, **fields) -> dict:
        with self.connect() as conn:
            return self.accept_in(conn, **fields)

    def accept_in(self, conn: sqlite3.Connection, *, event_id: str, source: str, category: str, title: str,
                  message: str, payload: dict, symbol: str | None = None, event_at: str | None = None,
                  status: str = "PENDING_APPROVAL") -> dict:
        """Idempotent insert inside the caller's transaction; conflicting content is rejected. ``status`` is the
        initial status: PENDING_APPROVAL (default), or HELD_BACKTEST / INFO_ONLY from the T-225 enforce path."""
        if not event_id or not message:
            raise ValueError("An event_id and message text are required")
        if status not in ("PENDING_APPROVAL", HELD_BACKTEST, INFO_ONLY):
            raise ValueError(f"Invalid initial inbox status {status!r}")
        body = _json(payload)
        existing = conn.execute("SELECT * FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone()
        if existing:
            if existing["payload_json"] != body:
                raise ValueError("event_id already exists with different content")
            return self._row(existing)
        conn.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol,"
                     " test, title, message, payload_json, status, segment) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (event_id, _now(), event_at, source, category, symbol, int(self.test), title, message, body,
                      status, segment_of(category, payload)))
        return self._row(conn.execute("SELECT * FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone())

    def get(self, event_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone()
        return self._row(row) if row else None

    def items(self, status: str | None = None, category: str | None = None, limit: int = 50,
              segment: str | None = None) -> list[dict]:
        clauses, values = [], []
        for column, value in (("status", status), ("category", category), ("segment", segment)):
            if value:
                clauses.append(f"{column}=?")
                values.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connect() as conn:
            rows = conn.execute(f"SELECT * FROM notification_inbox {where} ORDER BY COALESCE(event_at, received_at) DESC,"
                                " rowid DESC LIMIT ?", (*values, limit)).fetchall()
        return [self._row(row) for row in rows]

    def counts(self) -> dict[str, int]:
        with self.connect() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS n FROM notification_inbox GROUP BY status").fetchall()
        return {row["status"]: row["n"] for row in rows}

    def pending_by_segment(self) -> dict[str, int]:
        with self.connect() as conn:
            rows = conn.execute("SELECT segment, COUNT(*) AS n FROM notification_inbox WHERE status='PENDING_APPROVAL'"
                                " GROUP BY segment").fetchall()
        found = {row["segment"]: row["n"] for row in rows}
        return {segment: found.get(segment, 0) for segment in SEGMENTS}

    def decide(self, event_id: str, approve: bool, note: str = "", also_from: str | None = None) -> dict:
        """Approve or reject a PENDING_APPROVAL item. ``also_from`` admits one more source status (only an
        approval of a HELD_BACKTEST item with backtest_gate.allow_override true and a written reason uses it)."""
        with self.connect() as conn:
            row = conn.execute("SELECT status FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone()
            if row is None:
                raise KeyError(event_id)
            if row["status"] != "PENDING_APPROVAL" and not (also_from and row["status"] == also_from):
                raise ValueError(f"Already {row['status']}")
            status = "APPROVED" if approve else "REJECTED"
            forward = None if approve else "NOT_FORWARDED"
            if approve and self.test:
                forward = "TEST_NEVER_FORWARDED"
            conn.execute("UPDATE notification_inbox SET status=?, decided_at=?, decision_note=?, forward_status=?"
                         " WHERE event_id=?", (status, _now(), note[:500], forward, event_id))
        return self.get(event_id)

    def pending_forward(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM notification_inbox WHERE status='APPROVED' AND test=0"
                                " AND (forward_status IS NULL OR forward_status='FORWARDING_DISABLED')"
                                " ORDER BY rowid LIMIT 20").fetchall()
        return [self._row(row) for row in rows]

    def mark_forward(self, event_id: str, status: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE notification_inbox SET forward_status=?, forwarded_at=? WHERE event_id=?",
                         (status, _now() if status == "FORWARDED" else None, event_id))

    @staticmethod
    def _row(row: sqlite3.Row) -> dict:
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        item["test"] = bool(item["test"])
        return item


def trade_event_text(event: dict) -> tuple[str, str]:
    """Title and message for Orchestrator / Tracker trade events, reusing the notifier's formatter."""
    from telegram_bot.api import _format_message
    token = event.get("event_type") or event.get("decision") or "EVENT"
    return f"{token} · {event.get('underlying') or event.get('instrument') or 'NIFTY'}", _format_message(event)
