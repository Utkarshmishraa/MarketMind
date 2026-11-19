"""Approval inbox: every outbound notification stops here until a person approves it.

Live items live in the Orchestrator database; TEST / HISTORICAL REPLAY items live in the replay
database. Approval records a decision only: nothing is ever forwarded outside the app (T-1183).
"""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator
from ideas import clock as clk
from ideas.sqlite_rows import SchemaCache, rows_at_once

STATUSES = ("PENDING_APPROVAL", "APPROVED", "REJECTED", "HELD_BACKTEST", "INFO_ONLY", "ALERT_ONLY", "LAPSED")
# T-225 Batch 3 (risk.yaml backtest_gate.mode: enforce only): HELD_BACKTEST = an idea event the backtest gate held
# before approval (listed with its reason, never pending, never approvable: T-2127 / T-2138, Watch only);
# INFO_ONLY = the NIFTY 09:30 index plan under backtest_gate.index_plan: info_only (shown, never approvable).
# Neither is counted as pending. With the committed config (mode: advisory) no row ever gets either status.
HELD_BACKTEST, INFO_ONLY = "HELD_BACKTEST", "INFO_ONLY"
# T-229 (R-074): ALERT_ONLY = information in the alerts feed, never approvable, never pending: an event about the user's
# own position, a notice, an entry card held by a rule (hold_note says which), a lifecycle row once its session is over
# (T-3111, close_notice); LAPSED = an ENTRY card whose actionable window passed (decision_note 'lapsed: ...').
# Neither is counted as pending. Every status change is appended to history_json; no row is ever deleted.
ALERT_ONLY, LAPSED = "ALERT_ONLY", "LAPSED"
PERSONAL_NOTE = "Your own position's event: shown in alerts, nothing to approve"
OLD_PERSONAL_NOTE = "T-229: personal event, not approvable"   # every ALERT_ONLY row stored before T-3111 carries it
NOTICE_NOTES = {"IDEA_CANCELLED": "Cancelled before its entry traded: a notice, nothing to approve",
                "SIGNAL_INVALIDATED": "Cancelled before its entry traded: a notice, nothing to approve",
                "IDEA_WITHDRAWN": "Withdrawn: a notice, nothing to approve",
                "ENTRY_MISSED": "Seen too late to enter: a notice, nothing to approve",
                "LEVELS_CORRECTED": "Levels corrected: a notice, nothing to approve"}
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


def hold_note(category: str | None, payload: dict | None) -> str:
    """T-3111 (6 Nov: 85 held entry cards read "T-229: personal event, not approvable"; every ALERT_ONLY row got the
    personal note): why an ALERT_ONLY row cannot be approved, in plain words, from what its own payload recorded."""
    body = payload if isinstance(payload, dict) else {}
    if category in ALERT_CATEGORIES:
        return PERSONAL_NOTE
    kind = str(body.get("event_type") or "").upper()
    if kind in NOTICE_NOTES:
        return NOTICE_NOTES[kind]
    detail = body.get("detail") if isinstance(body.get("detail"), dict) else {}
    fact = detail.get("market_now")
    if isinstance(fact, dict) and fact.get("held") and fact.get("label"):
        return f"Information only: {fact['label']}"
    cap = body.get("side_cap")   # rows stored while the same-side limit existed (before T-3092)
    if isinstance(cap, dict):
        return f"Information only: same-side limit. {cap.get('reason') or cap.get('text') or ''}".strip()
    return "Information only: nothing to approve (no reason recorded)"


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False, default=str)


ALERT_CATEGORIES = ("TRADE", "PERSONAL_TRADE")   # T-586 (T-911: the alert service now decides what is an alert)
# T-2130: an inbox row's idea (payload idea_id), as one indexed expression (inbox_idea): every reader that selects rows
# by idea uses this exact text, so SQLite matches it to the index instead of decoding every row's payload. json_valid
# first: a malformed payload (none is written by accept_in) must never make an insert or the index build fail.
IDEA_ID_EXPR = "(CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.idea_id') END)"

# T-2402 (owner 2 Nov 2026: "alerts reach half an hour or an hour later"): every row carries ``latency_s`` = received_at
# - event_at in seconds. For an idea event event_at is its signal bar's CLOSE (ideas.service._note_latency), so this is
# the end-to-end delay bar close -> on the Desk. ``latency_summary`` reads it per group over one session's idea rows:
# the live check is its all.p90_seconds against the 90 s target. Bookkeeping rows whose event_at is not a bar (sweeps,
# withdrawals, level corrections) are left out of the summary; they still carry the field.
LATENCY_SKIP_EVENTS = frozenset({"TRACKING_ENDED", "IDEA_EXPIRED", "IDEA_WITHDRAWN", "LEVELS_CORRECTED"})
LATENCY_ENTRY_EVENTS = frozenset({"IDEA", "ACTIVATED", "NEW_IDEA"})
# T-3617: NOT_OFFERED (an information row: a trigger the lane did not offer, never an exit) is a notice; counted as an
# exit it made the 13 Nov 'exit' p90 1087 s out of the options lane's 'Missed: seen 18 min after' rows
LATENCY_NOTICE_EVENTS = frozenset({"WATCHLIST", "APPROACHING", "ENTRY_MISSED", "IDEA_CANCELLED", "NOT_OFFERED"})
# T-3892 (live 17 Nov 2026: alert latency p90 1,043 s, made by 81 'not offered' rows, 26 of them "Missed: seen 17 min
# after its candle"): a NOT_OFFERED row is no alert (INFO: no sound, no banner), and its lateness is the lane first
# seeing the setup, which the lane's own log and the first-sight figure measure. It keeps its notice group and is left
# out of the headline ``all`` (the alerts' bar close -> on the Desk) and of the worst rows
LATENCY_NOT_ALERTS = frozenset({"NOT_OFFERED"})
LATENCY_IDEA_CATEGORIES = ("OPTION_IDEA", "STOCK_IDEA", "WATCHLIST")


def lifecycle_note(reason: str) -> str:
    """The note of a lifecycle row whose window ended (Inbox.close_notice and its read-time copy, monitor.project_lapses)."""
    return f"Update kept for the record, nothing to decide ({reason})"[:500]


def latency_seconds(received_at: Any, event_at: Any) -> float | None:
    """received_at - event_at in seconds (one decimal); None when either is missing, unreadable or naive."""
    try:
        got = datetime.fromisoformat(str(received_at).replace("Z", "+00:00"))
        when = datetime.fromisoformat(str(event_at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if got.tzinfo is None or when.tzinfo is None:
        return None
    return round((got - when).total_seconds(), 1)


def _pct(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))]


def latency_summary(rows: Iterable[dict], target_s: float, worst: int = 5) -> dict:
    """T-2402 (pure): ``rows`` = idea inbox rows (event_id, symbol, category, event_type, family, received_at,
    event_at). Per group (entries / early notices / exits, and by lane: staged = the 1-minute fast pass, intraday =
    the 5-minute slow option lane, equity) and over all: n, p50 / p90 / max seconds, share within ``target_s``, and the
    ``worst`` latest rows. Rows of LATENCY_SKIP_EVENTS or without both times are not counted; a LATENCY_NOT_ALERTS row
    counts in its notice groups and its own group "not offered" only, never in ``all`` or ``worst`` (T-3892)."""
    groups: dict[str, list[float]] = {}
    late: list[dict] = []
    for row in rows:
        kind = str(row.get("event_type") or "").upper()
        seconds = latency_seconds(row.get("received_at"), row.get("event_at"))
        if not kind or kind in LATENCY_SKIP_EVENTS or seconds is None:
            continue
        family = str(row.get("family") or "")
        lane = ("equity" if row.get("category") == "STOCK_IDEA" else "staged" if family.startswith("STAGED")
                or row.get("category") == "WATCHLIST" else "intraday" if family.startswith("INTRADAY") else "other")
        what = ("entry" if kind in LATENCY_ENTRY_EVENTS else "notice" if kind in LATENCY_NOTICE_EVENTS else "exit")
        alert = kind not in LATENCY_NOT_ALERTS
        for key in (("all",) if alert else ("not offered",)) + (what, f"{lane} {what}"):
            groups.setdefault(key, []).append(seconds)
        if not alert:
            continue
        late.append({"symbol": row.get("symbol"), "event_type": kind, "family": family or None,
                     "event_at": row.get("event_at"), "received_at": row.get("received_at"), "latency_s": seconds})

    def block(values: list[float]) -> dict:
        return {"events": len(values), "p50_seconds": _pct(values, 0.5), "p90_seconds": _pct(values, 0.9),
                "max_seconds": max(values) if values else None,
                "within_target_pct": round(100 * sum(v <= target_s for v in values) / len(values), 1)
                if values else None}
    late.sort(key=lambda r: -r["latency_s"])
    return {"target_seconds": target_s, "reference": "received_at - event_at; event_at is the signal bar's CLOSE",
            "all": block(groups.get("all", [])),
            "groups": {k: block(v) for k, v in sorted(groups.items()) if k != "all"}, "worst": late[:worst]}


class Inbox:
    # T-586: the Orchestrator's SSE bus (ideas.events.attach); None = silent (replay stores, tests).
    change_bus = None

    def __init__(self, database_path: Path, test: bool = False) -> None:
        self.database_path, self.test = Path(database_path), test
        self._schema = SchemaCache()   # T-2195: columns re-read only when the schema version moves

    def _rows(self, conn: sqlite3.Connection, where: str, order: str, params=(), tail: str = "",
              tail_params=()) -> list[dict]:
        """T-2195 / T-2274: every column of the matching rows in ONE sqlite3 step (ideas.sqlite_rows: one GIL hand-off
        per row made a 100-row list 0.2-1 s while another thread of the process ran)."""
        return rows_at_once(conn, "notification_inbox", self._schema.names(conn, "notification_inbox"), where=where,
                            order=order, params=params, tail=tail, tail_params=tail_params)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        # T-2930: this thread's pooled connection, change hints published after the commit (events.announced_connection)
        from ideas import events as change_events
        with change_events.announced_connection(self.database_path) as connection:
            yield connection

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

    def close_notice(self, event_id: str, reason: str, by: str = "lapse sweep",
                     conn: sqlite3.Connection | None = None) -> bool:
        """T-3111 (6 Nov: target rows read "lapsed: end of session"): a lifecycle row (target, trail, stop) was never a
        decision, so nothing lapsed: PENDING_APPROVAL -> ALERT_ONLY with what happened. Idempotent."""
        note = lifecycle_note(reason)
        if conn is not None:
            return self._transition(conn, event_id, ALERT_ONLY, note, by)
        with self.connect() as own:
            return self._transition(own, event_id, ALERT_ONLY, note, by)

    def restore(self, event_id: str, note: str = "restored by operator") -> bool:
        """Undo a lapse (LAPSED -> PENDING_APPROVAL), recorded in the history. The next sweep applies the lapse rules
        again, so this corrects a wrong rule or migration; it does not revive an item whose window has passed."""
        with self.connect() as conn:
            return self._transition(conn, event_id, "PENDING_APPROVAL", note, "restore", only_from=LAPSED)

    def accept(self, **fields) -> dict:
        with self.connect() as conn:
            return self.accept_in(conn, **fields)

    def accept_in(self, conn: sqlite3.Connection, *, event_id: str, source: str, category: str, title: str,
                  message: str, payload: dict, symbol: str | None = None, event_at: str | None = None,
                  status: str = "PENDING_APPROVAL") -> dict:
        """Idempotent insert inside the caller's transaction; conflicting content is rejected. ``status`` is the
        initial status: PENDING_APPROVAL (default), INFO_ONLY, HELD_BACKTEST (history and its tests: no live writer since
        T-3591, D-013) or ALERT_ONLY for T-229 personal events."""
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
        note = hold_note(category, payload) if status == ALERT_ONLY else None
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

    def latency_rows(self, since: str) -> list[dict]:
        """T-2402: the idea rows (LATENCY_IDEA_CATEGORIES, not test) received at or after ``since`` (UTC ISO, the
        format received_at is written in) with their event type and idea family, for ``latency_summary``."""
        marks = ",".join("?" * len(LATENCY_IDEA_CATEGORIES))
        base = (f"SELECT n.event_id, n.symbol, n.category, n.received_at, n.event_at,"
                f" json_extract(n.payload_json,'$.event_type') AS event_type{{family}} FROM notification_inbox n{{join}}"
                f" WHERE n.received_at >= ? AND n.test = 0 AND n.category IN ({marks}) AND json_valid(n.payload_json)")
        idea_of_row = IDEA_ID_EXPR.replace("payload_json", "n.payload_json")
        with self.connect() as conn:
            try:   # the family comes from the idea row (same database); a store without it still reads its rows
                rows = conn.execute(base.format(family=", i.family AS family",
                                                join=f" LEFT JOIN ideas i ON i.idea_id = {idea_of_row}"),
                                    (since, *LATENCY_IDEA_CATEGORIES)).fetchall()
            except sqlite3.OperationalError:
                rows = conn.execute(base.format(family="", join=""), (since, *LATENCY_IDEA_CATEGORIES)).fetchall()
        return [dict(r) for r in rows]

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
                for row in self._rows(conn, f"event_id IN ({','.join('?' * len(chunk))})", "rowid", chunk):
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
                for row in rows_at_once(conn, "notification_inbox", ["event_id", "status"], order="rowid",
                                        where=f"event_id IN ({','.join('?' * len(chunk))})", params=chunk):
                    found[row["event_id"]] = row["status"]
        return found

    def _visible(self, conn: sqlite3.Connection, include_quarantined: bool) -> str:
        """T-365: SQL condition hiding REPLAYED_INTO_LIVE rows (empty when shown or the column does not exist)."""
        if include_quarantined:
            return ""
        columns = set(self._schema.names(conn, "notification_inbox"))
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
            rows = self._rows(conn, " AND ".join(clauses), "COALESCE(event_at, received_at) DESC, rowid DESC", values,
                              "LIMIT ?", (limit,))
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
            rows = self._rows(conn, " AND ".join(clauses), f"COALESCE(event_at, received_at) {order}, rowid {order}",
                              values, "LIMIT ?", (limit,))
        return [self._row(row) for row in rows]

    def counts(self, include_quarantined: bool = False) -> dict[str, int]:
        with self.connect() as conn:
            visible = self._visible(conn, include_quarantined)
            text = conn.execute("SELECT json_group_object(status, n) FROM (SELECT status, COUNT(*) AS n"
                                " FROM notification_inbox" + (f" WHERE {visible}" if visible else "")
                                + " GROUP BY status)").fetchone()[0]   # T-2195: one sqlite3 step
        return json.loads(text)

    def pending_by_segment(self) -> dict[str, int]:
        """PENDING_APPROVAL only: ALERT_ONLY, LAPSED, HELD_BACKTEST and INFO_ONLY are never counted as pending."""
        with self.connect() as conn:
            visible = self._visible(conn, False)
            text = conn.execute("SELECT json_group_array(json_array(segment, n)) FROM (SELECT segment, COUNT(*) AS n"
                                " FROM notification_inbox WHERE status='PENDING_APPROVAL'"
                                + (f" AND {visible}" if visible else "") + " GROUP BY segment)").fetchone()[0]
        found = {segment: n for segment, n in json.loads(text)}   # T-2195: one sqlite3 step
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
        if item.get("decision_note") == OLD_PERSONAL_NOTE:   # T-3111: a row stored before says its real reason on read
            item["decision_note"] = hold_note(item.get("category"), item["payload"])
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
