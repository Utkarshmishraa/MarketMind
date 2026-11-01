"""Approval inbox: every outbound notification stops here until a person approves it.

Live items live in the Orchestrator database; TEST / HISTORICAL REPLAY items live in the replay
database. Approval records a decision only: nothing is ever forwarded outside the app (T-1183).
"""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator
from ideas import clock as clk

STATUSES = ("PENDING_APPROVAL", "APPROVED", "REJECTED", "HELD_BACKTEST", "INFO_ONLY", "ALERT_ONLY", "LAPSED")
# T-225 Batch 3 (risk.yaml backtest_gate.mode: enforce only): HELD_BACKTEST = an idea event the backtest gate held
# before approval (listed with its reason, never pending, never approvable: T-2127 / T-2138, Watch only);
# INFO_ONLY = the NIFTY 09:30 index plan under backtest_gate.index_plan: info_only (shown, never approvable).
# Neither is counted as pending. With the committed config (mode: advisory) no row ever gets either status.
HELD_BACKTEST, INFO_ONLY = "HELD_BACKTEST", "INFO_ONLY"
# T-229 (R-074): ALERT_ONLY = a PERSONAL_TRADE event about the user's own position (alerts feed only, never
# approvable, never pending); LAPSED = a pending item whose actionable window passed (decision_note 'lapsed: ...').
# Neither is counted as pending. Every status change is appended to history_json; no row is ever deleted.
ALERT_ONLY, LAPSED = "ALERT_ONLY", "LAPSED"
PERSONAL_NOTE = "T-229: personal event, not approvable"
SEGMENTS = ("STOCK", "FNO")
FNO_CATEGORIES = {"OPTION_IDEA", "WATCHLIST", "INDEX_PLAN"}
_log = logging.getLogger(__name__)


def segment_of(category: str, payload: dict | None = None) -> str:
    """STOCK for cash-equity ideas, FNO for options, index plans and Orchestrator/Tracker F&O trades."""
    if category == "STOCK_IDEA":
        return "STOCK"
    if category in ("TRADE", "PERSONAL_TRADE") and (payload or {}).get("kind") == "EQUITY":
        return "STOCK"
    return "FNO"


def _now() -> str:
    return clk.now().isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False, default=str)


ALERT_CATEGORIES = ("TRADE", "PERSONAL_TRADE")   # T-586 (T-911: the alert service now decides what is an alert)
# T-2130: an inbox row's idea (payload idea_id), as one indexed expression (inbox_idea): every reader that selects rows
# by idea uses this exact text, so SQLite matches it to the index instead of decoding every row's payload. json_valid
# first: a malformed payload (none is written by accept_in) must never make an insert or the index build fail.
IDEA_ID_EXPR = "(CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.idea_id') END)"


class Inbox:
    # T-586: the Orchestrator's SSE bus (ideas.events.attach); None = silent (replay stores, tests).
    change_bus = None

    def __init__(self, database_path: Path, test: bool = False) -> None:
        self.database_path, self.test = Path(database_path), test

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        from ideas import events as change_events
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                yield connection
            change_events.flush(connection)   # T-586: announce only what committed
        finally:
            change_events.discard(connection)
            connection.close()

    def _note(self, conn: sqlite3.Connection, event_id: str, status: str, *, category: str | None = None,
              source: str | None = None, payload: dict | None = None, new: bool = False) -> None:
        """T-586: queue the change hints for this row; published after the owning connection commits."""
        if self.change_bus is None:
            return
        from ideas import events as change_events
        change_events.note(conn, self.change_bus, "inbox_changed", [event_id], status=status)
        # T-911: alert_raised is published by the one alert service (ideas/alerts/service.report_in) with the
        # alert id, only when it decides an alert fired; the inbox no longer announces alerts itself.
        if new and source == "TRACKER" and category in ALERT_CATEGORIES:
            body = payload or {}
            ref = body.get("position_id") or body.get("trade_id") or body.get("id") or event_id
            change_events.note(conn, self.change_bus, "position_changed", [ref], category=category)

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS notification_inbox (
                event_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, event_at TEXT, source TEXT NOT NULL,
                category TEXT NOT NULL, symbol TEXT, test INTEGER NOT NULL, title TEXT NOT NULL,
                message TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL,
                decided_at TEXT, decision_note TEXT, forwarded_at TEXT, forward_status TEXT)""")   # T-1183: last two unused
            conn.execute("CREATE INDEX IF NOT EXISTS inbox_status ON notification_inbox(status, received_at)")
            # the alert-service backfill reads WHERE received_at >= ? ORDER BY received_at without a status
            conn.execute("CREATE INDEX IF NOT EXISTS inbox_received ON notification_inbox(received_at)")
            # T-2125: items() / select() order by event time (else arrival); without these every read sorted the
            # status's rows (or the whole inbox for the unfiltered newest page) in a temp b-tree
            conn.execute("CREATE INDEX IF NOT EXISTS inbox_status_time ON notification_inbox"
                         "(status, COALESCE(event_at, received_at))")
            conn.execute("CREATE INDEX IF NOT EXISTS inbox_time ON notification_inbox(COALESCE(event_at, received_at))")
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(notification_inbox)")}
            if "segment" not in columns:
                conn.execute("ALTER TABLE notification_inbox ADD COLUMN segment TEXT")
            if "history_json" not in columns:   # T-229: every status transition {at, from, to, note, by}
                conn.execute("ALTER TABLE notification_inbox ADD COLUMN history_json TEXT")
            if "decision_snapshot" not in columns:   # T-250 ADR-9: what the person saw when deciding (nullable JSON)
                conn.execute("ALTER TABLE notification_inbox ADD COLUMN decision_snapshot TEXT")
            if "provenance" not in columns:   # T-365: REPLAYED_INTO_LIVE rows are hidden from reads by default
                conn.execute("ALTER TABLE notification_inbox ADD COLUMN provenance TEXT")
            # T-2130: counts() groups by status with the T-365 provenance filter; on this index both are in the index,
            # so the count reads index entries only, never the rows (payload / history JSON); made after the column
            conn.execute("CREATE INDEX IF NOT EXISTS inbox_status_provenance ON notification_inbox(status, provenance)")
            # T-2130: journal.load (an idea's cards, e.g. its process-notes click) found rows by payload idea_id
            # through a scan of the whole inbox
            conn.execute(f"CREATE INDEX IF NOT EXISTS inbox_idea ON notification_inbox({IDEA_ID_EXPR})")
            conn.execute("CREATE TABLE IF NOT EXISTS inbox_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL,"
                         " rows INTEGER NOT NULL)")
            for event_id, category, body in conn.execute("SELECT event_id, category, payload_json FROM notification_inbox"
                                                          " WHERE segment IS NULL").fetchall():
                conn.execute("UPDATE notification_inbox SET segment=? WHERE event_id=?",
                             (segment_of(category, json.loads(body)), event_id))
            # T-229 migration 1 (idempotent): personal events are alerts about the user's own positions, not items
            # to approve. Only PENDING rows change; an approved or rejected personal row keeps its decision.
            personal = [r["event_id"] for r in conn.execute(
                "SELECT event_id FROM notification_inbox WHERE category='PERSONAL_TRADE' AND status='PENDING_APPROVAL'")]
            moved = sum(self._transition(conn, event_id, ALERT_ONLY, PERSONAL_NOTE, "T-229 migration")
                        for event_id in personal)
            if moved:
                self.mark_migration(conn, "t229_personal_alert_only", moved)
        # T-911: the alert service tables (numbered migrations, ideas/ideas/persistence_migrations.py) exist
        # before the first row is accepted, also for a store that only uses its inbox.
        from ideas.ideas.persistence_migrations import ensure_persistence_schema
        ensure_persistence_schema(self.database_path)

    @staticmethod
    def mark_migration(conn: sqlite3.Connection, name: str, rows: int) -> None:
        conn.execute("INSERT INTO inbox_migrations (name, applied_at, rows) VALUES (?,?,?) ON CONFLICT(name) DO"
                     " UPDATE SET rows=rows+excluded.rows, applied_at=excluded.applied_at", (name, _now(), rows))

    def migrations(self) -> dict[str, int]:
        with self.connect() as conn:
            return {r["name"]: r["rows"] for r in conn.execute("SELECT name, rows FROM inbox_migrations")}

    def _transition(self, conn: sqlite3.Connection, event_id: str, status: str, note: str, by: str,
                    only_from: str = "PENDING_APPROVAL") -> bool:
        """Status change with a recorded reason (history_json keeps every transition). False when the row is no
        longer in ``only_from`` (another sweep or a person decided it first)."""
        row = conn.execute("SELECT status, history_json FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone()
        if row is None or row["status"] != only_from:
            return False
        history = json.loads(row["history_json"] or "[]")
        at = _now()
        history.append({"at": at, "from": row["status"], "to": status, "note": note[:500], "by": by})
        cursor = conn.execute("UPDATE notification_inbox SET status=?, decided_at=?, decision_note=?,"
                              " history_json=? WHERE event_id=? AND status=?",
                              (status, at if status != "PENDING_APPROVAL" else None,
                               note[:500] if status != "PENDING_APPROVAL" else None, _json(history),
                               event_id, only_from))
        if cursor.rowcount == 1:
            self._note(conn, event_id, status)
        return cursor.rowcount == 1

    def lapse(self, event_id: str, reason: str, by: str = "lapse sweep",
              conn: sqlite3.Connection | None = None) -> bool:
        """PENDING_APPROVAL -> LAPSED with decision_note 'lapsed: <reason>'. Idempotent; never touches a decided row.
        Reversible with ``restore`` (the history keeps the earlier status)."""
        note = reason if reason.startswith("lapsed: ") else f"lapsed: {reason}"
        if conn is not None:
            return self._transition(conn, event_id, LAPSED, note, by)
        with self.connect() as own:
            return self._transition(own, event_id, LAPSED, note, by)

    def restore(self, event_id: str, note: str = "restored by operator") -> bool:
        """Undo a lapse (LAPSED -> PENDING_APPROVAL), recorded in the history. The next sweep applies the lapse rules
        again, so this corrects a wrong rule or migration; it does not revive an item whose window has passed."""
        with self.connect() as conn:
            return self._transition(conn, event_id, "PENDING_APPROVAL", note, "restore", only_from=LAPSED)

    def reopen_in(self, conn: sqlite3.Connection, event_id: str, *, note: str, by: str, payload: dict,
                  title: str) -> dict | None:
        """T-2014: an information-only card whose hold has gone (the same-side cap freed a slot) becomes approvable:
        ALERT_ONLY -> PENDING_APPROVAL inside the caller's transaction, recorded in the history, with the producer's
        updated payload and title (same event, same levels: the card the trader was shown). The row keeps its
        received_at, so its approval window is the one it had. The one alert service judges the row again. Returns the
        row, or None when it is no longer ALERT_ONLY."""
        if not self._transition(conn, event_id, "PENDING_APPROVAL", note, by, only_from=ALERT_ONLY):
            return None
        conn.execute("UPDATE notification_inbox SET payload_json=?, title=? WHERE event_id=?",
                     (_json(payload), title, event_id))
        row = self._row(conn.execute("SELECT * FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone())
        from ideas.alerts import service as alert_service
        alert_service.report_reopened_row(conn, row, bus=self.change_bus)
        return row

    def accept(self, **fields) -> dict:
        with self.connect() as conn:
            return self.accept_in(conn, **fields)

    def accept_in(self, conn: sqlite3.Connection, *, event_id: str, source: str, category: str, title: str,
                  message: str, payload: dict, symbol: str | None = None, event_at: str | None = None,
                  status: str = "PENDING_APPROVAL") -> dict:
        """Idempotent insert inside the caller's transaction; conflicting content is rejected. ``status`` is the
        initial status: PENDING_APPROVAL (default), HELD_BACKTEST / INFO_ONLY from the T-225 enforce path, or
        ALERT_ONLY for T-229 personal events."""
        if not event_id or not message:
            raise ValueError("An event_id and message text are required")
        if status not in ("PENDING_APPROVAL", HELD_BACKTEST, INFO_ONLY, ALERT_ONLY):
            raise ValueError(f"Invalid initial inbox status {status!r}")
        body = _json(payload)
        existing = conn.execute("SELECT * FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone()
        if existing:
            if existing["payload_json"] != body:
                raise ValueError("event_id already exists with different content")
            return self._row(existing)
        note = PERSONAL_NOTE if status == ALERT_ONLY else None
        conn.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol,"
                     " test, title, message, payload_json, status, segment, decision_note)"
                     " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (event_id, _now(), event_at, source, category, symbol, int(self.test), title, message, body,
                      status, segment_of(category, payload), note))
        self._note(conn, event_id, status, category=category, source=source, payload=payload, new=True)
        row = self._row(conn.execute("SELECT * FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone())
        # T-911: the row is the producer's fact; the one alert service decides (same transaction) whether it is an alert
        from ideas.alerts import service as alert_service
        alert_service.report_inbox_row(conn, row, bus=self.change_bus)
        return row

    def conflict_record(self, event_id: str, payload: dict) -> dict:
        """T-446 (01 F10, D10): an outbox event whose event_id already exists with different content is recorded as
        ``outbox_conflict`` with both payload hashes (sha256 of the canonical JSON), not dropped silently."""
        import hashlib

        with self.connect() as conn:
            row = conn.execute("SELECT payload_json FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone()
        digest = lambda text: hashlib.sha256(text.encode("utf-8")).hexdigest()  # noqa: E731
        return {"event_id": event_id, "incoming_payload_hash": digest(_json(payload)),
                "existing_payload_hash": digest(row["payload_json"]) if row else None}

    def get(self, event_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone()
        return self._row(row) if row else None

    def get_many(self, event_ids: Iterable[str]) -> dict[str, dict]:
        ids = sorted(set(event_ids))
        found: dict[str, dict] = {}
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                for row in conn.execute(f"SELECT * FROM notification_inbox WHERE event_id IN ({','.join('?' * len(chunk))})",
                                        chunk):
                    found[row["event_id"]] = self._row(row)
        return found

    def statuses(self, event_ids: Iterable[str]) -> dict[str, str]:
        """T-1680: {event_id: status} only. The ideas list needs each event's inbox status; get_many decoded every
        row's payload and history JSON for it (37-90 ms on a 400-idea list)."""
        ids = sorted(set(event_ids))
        found: dict[str, str] = {}
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                for row in conn.execute("SELECT event_id, status FROM notification_inbox WHERE event_id IN"
                                        f" ({','.join('?' * len(chunk))})", chunk):
                    found[row["event_id"]] = row["status"]
        return found

    @staticmethod
    def _visible(conn: sqlite3.Connection, include_quarantined: bool) -> str:
        """T-365: SQL condition hiding REPLAYED_INTO_LIVE rows (empty when shown or the column does not exist)."""
        if include_quarantined:
            return ""
        columns = {row[1] for row in conn.execute("PRAGMA table_info(notification_inbox)")}
        return "(provenance IS NULL OR provenance <> 'REPLAYED_INTO_LIVE')" if "provenance" in columns else ""

    def items(self, status: str | None = None, category: str | None = None, limit: int = 50,
              segment: str | None = None, include_quarantined: bool = False) -> list[dict]:
        clauses, values = [], []
        for column, value in (("status", status), ("category", category), ("segment", segment)):
            if value:
                clauses.append(f"{column}=?")
                values.append(value)
        with self.connect() as conn:
            visible = self._visible(conn, include_quarantined)
            clauses += [visible] if visible else []
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(f"SELECT * FROM notification_inbox {where} ORDER BY COALESCE(event_at, received_at) DESC,"
                                " rowid DESC LIMIT ?", (*values, limit)).fetchall()
        return [self._row(row) for row in rows]

    def select(self, *, statuses: Iterable[str], categories: Iterable[str] | None = None,
               segment: str | None = None, oldest_first: bool = True, limit: int = 500,
               include_quarantined: bool = False, not_before: str | None = None) -> list[dict]:
        """T-229 read for the approval queue and the alerts feed. Oldest first (event time, then arrival) keeps the
        queue order fixed: new items append below and nothing reorders on refresh. T-1703: ``not_before`` (an ISO
        date or time) leaves out rows whose stored event time (else arrival) sorts before it; rows without either stay."""
        statuses = sorted(statuses)
        clauses, values = [f"status IN ({','.join('?' * len(statuses))})"], list(statuses)
        if not_before:
            clauses.append("(COALESCE(event_at, received_at) IS NULL OR COALESCE(event_at, received_at) >= ?)")
            values.append(not_before)
        if categories is not None:
            cats = sorted(categories)
            clauses.append(f"category IN ({','.join('?' * len(cats))})")
            values += cats
        if segment:
            clauses.append("segment=?")
            values.append(segment)
        order = "ASC" if oldest_first else "DESC"
        with self.connect() as conn:
            visible = self._visible(conn, include_quarantined)
            clauses += [visible] if visible else []
            rows = conn.execute(f"SELECT * FROM notification_inbox WHERE {' AND '.join(clauses)}"
                                f" ORDER BY COALESCE(event_at, received_at) {order}, rowid {order} LIMIT ?",
                                (*values, limit)).fetchall()
        return [self._row(row) for row in rows]

    def counts(self, include_quarantined: bool = False) -> dict[str, int]:
        with self.connect() as conn:
            visible = self._visible(conn, include_quarantined)
            rows = conn.execute("SELECT status, COUNT(*) AS n FROM notification_inbox"
                                + (f" WHERE {visible}" if visible else "") + " GROUP BY status").fetchall()
        return {row["status"]: row["n"] for row in rows}

    def pending_by_segment(self) -> dict[str, int]:
        """PENDING_APPROVAL only: ALERT_ONLY, LAPSED, HELD_BACKTEST and INFO_ONLY are never counted as pending."""
        with self.connect() as conn:
            visible = self._visible(conn, False)
            rows = conn.execute("SELECT segment, COUNT(*) AS n FROM notification_inbox WHERE status='PENDING_APPROVAL'"
                                + (f" AND {visible}" if visible else "") + " GROUP BY segment").fetchall()
        found = {row["segment"]: row["n"] for row in rows}
        return {segment: found.get(segment, 0) for segment in SEGMENTS}

    def decide(self, event_id: str, approve: bool, note: str = "", snapshot: dict | None = None,
               extra=None) -> dict:
        """Approve or reject a PENDING_APPROVAL item (T-2138: only that status; a HELD_BACKTEST row is never approved)."""
        # T-250 ADR-9: ONE transaction. BEGIN IMMEDIATE takes the write lock before the read, the UPDATE is a
        # compare-and-swap on the status, and `snapshot` (what the person saw: gate verdicts, levels) plus the optional
        # `extra(conn)` writes (the equity hand-off outbox row) commit or roll back together with the approval.
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT status, history_json FROM notification_inbox WHERE event_id=?",
                               (event_id,)).fetchone()
            if row is None:
                raise KeyError(event_id)
            if row["status"] != "PENDING_APPROVAL":
                raise ValueError(f"Already {row['status']}")
            status = "APPROVED" if approve else "REJECTED"
            at = _now()
            history = json.loads(row["history_json"] or "[]")
            history.append({"at": at, "from": row["status"], "to": status, "note": note[:500], "by": "person"})
            cursor = conn.execute(
                "UPDATE notification_inbox SET status=?, decided_at=?, decision_note=?,"
                " history_json=?, decision_snapshot=? WHERE event_id=? AND status='PENDING_APPROVAL'",
                (status, at, note[:500], _json(history),
                 _json(snapshot) if snapshot is not None else None, event_id))
            if cursor.rowcount != 1:
                raise ValueError(f"Already {row['status']}")
            if extra is not None:
                extra(conn)
            self._note(conn, event_id, status)
        item = self.get(event_id)
        # T-1188 (spec 16): one INFO line per Desk decision, after the commit; item id, action and symbol only (the
        # free-text note is never logged). T-2593: plus the strategy and the gate policy version the card was judged
        # with (its frozen backtest_gate verdict; '-' when the card has none).
        payload = (item or {}).get("payload") or {}
        gate = payload.get("backtest_gate") if isinstance(payload.get("backtest_gate"), dict) else {}
        word = lambda value: "_".join(str(value or "-").split())   # noqa: E731 - one token per key=value pair
        _log.info("desk_action item=%s action=%s symbol=%s status=%s family=%s policy_version=%s test=%s", event_id,
                  "APPROVE" if approve else "REJECT", word((item or {}).get("symbol")), status,
                  word(gate.get("family") or payload.get("family")), word(gate.get("config_version")),
                  str(self.test).lower())
        return item

    def amend_snapshot(self, event_id: str, fields: dict) -> bool:
        """T-487: add fields to a decided item's stored decision snapshot (the link id, known only after the approval
        transaction). Existing keys are never overwritten: the snapshot stays what the person saw. False when there
        is no snapshot to amend."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT decision_snapshot FROM notification_inbox WHERE event_id=?", (event_id,)).fetchone()
            if row is None or not row["decision_snapshot"]:
                return False
            snap = json.loads(row["decision_snapshot"])
            snap.update({k: v for k, v in fields.items() if k not in snap})
            conn.execute("UPDATE notification_inbox SET decision_snapshot=? WHERE event_id=?", (_json(snap), event_id))
        return True

    @staticmethod
    def _row(row: sqlite3.Row) -> dict:
        item = dict(row)
        for retired in ("forwarded_at", "forward_status"):   # T-1183: no forwarder; old rows keep the columns
            item.pop(retired, None)
        item["payload"] = json.loads(item.pop("payload_json"))
        item["test"] = bool(item["test"])
        item["history"] = json.loads(item.pop("history_json", None) or "[]")
        snapshot = item.get("decision_snapshot")
        item["decision_snapshot"] = json.loads(snapshot) if snapshot else None
        return item


def trade_event_text(event: dict) -> tuple[str, str]:
    """Title and message for Orchestrator / Tracker trade events, with the formatter the notifier also uses (T-453:
    shared.contracts.notify_format, so the Orchestrator never imports the notifier service)."""
    from shared.contracts.notify_format import format_message
    token = event.get("event_type") or event.get("decision") or "EVENT"
    return f"{token} · {event.get('underlying') or event.get('instrument') or 'NIFTY'}", format_message(event)
