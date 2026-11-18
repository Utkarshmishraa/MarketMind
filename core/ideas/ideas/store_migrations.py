"""Schema creation and the one-time data migrations of the idea store (void premature expiries, flag double lifecycles,
quarantine replayed events). Repository role: reads and writes only the idea database; fails on a locked or corrupt
database."""
from __future__ import annotations

import logging
import json
import sqlite3
from ideas.inbox import Inbox
from ideas import clock as clk
from ideas.ideas.store_schema import (DOUBLE_LIFECYCLE, OUTCOME_EXIT_COLUMNS, PREMATURE_EXPIRY, PROVENANCE_COLUMNS,
                                      QUARANTINE_MIGRATION, REDERIVED_COLUMN, _APPEND_ONLY_SCHEMA, _ATTACH_SCHEMA,
                                      _DERIVATION_SCHEMA, _DIRECTION_SCHEMA, _EVIDENCE_SCHEMA, _LINKS_SCHEMA,
                                      _NOTIFY_LOG_SCHEMA, _OWN_LEVELS_SCHEMA, _QUARANTINE_SCHEMA, _RULE_VERSION_SCHEMA)
from ideas.ideas.store_rows import _ist_day, second_lifecycle_start

_log = logging.getLogger("ideas.ideas.store")   # the store's one log name (operations rows and filters keep it)


class IdeaMigrationsMixin:
    """The schema and one-time migrations part of ideas.ideas.store.IdeaStore."""

    def initialize(self) -> None:
        self.inbox.initialize()
        # T-494: make journal and alert evidence tables at startup, before any read route can touch them.
        from ideas.ideas.persistence_migrations import ensure_persistence_schema
        ensure_persistence_schema(self.database_path)
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS idea_daily_bars (symbol TEXT NOT NULL, session TEXT NOT NULL,
                    open REAL, high REAL, low REAL, close REAL, volume REAL, PRIMARY KEY (symbol, session));
                CREATE TABLE IF NOT EXISTS idea_scans (scan_id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                    as_of TEXT NOT NULL, mode TEXT NOT NULL, config_version TEXT, payload_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS ideas (idea_id TEXT PRIMARY KEY, mode TEXT NOT NULL, kind TEXT, symbol TEXT,
                    side TEXT, family TEXT, horizon TEXT, status TEXT, opened_session TEXT, entry_at TEXT,
                    updated_at TEXT, payload_json TEXT NOT NULL);
                -- T-2125: the per-session reads (save-time sibling check, direction arbiter, /ideas?session, why
                -- quiet) scanned every idea; the newest-first /ideas page sorted every idea
                CREATE INDEX IF NOT EXISTS ideas_session_symbol ON ideas(opened_session, symbol);
                CREATE INDEX IF NOT EXISTS ideas_entry ON ideas(entry_at);
                -- T-3341: the signal plan read (latest_signal_plan, the Tracker's recheck of every held leg) walked the
                -- whole ideas table newest first by entry_at, reading each row, to find the few open ideas. Led by
                -- status, so the per-session reads (mode + session, no status) keep ideas_session_symbol
                CREATE INDEX IF NOT EXISTS ideas_status_mode_side ON ideas(status, mode, side, entry_at);
                CREATE TABLE IF NOT EXISTS idea_events (event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL,
                    mode TEXT NOT NULL, type TEXT NOT NULL, at TEXT NOT NULL, price REAL, detail_json TEXT NOT NULL,
                    message TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idea_events_at ON idea_events(at);
                -- every per-idea read (WHERE idea_id [IN] ...) walked the whole append-only event log
                CREATE INDEX IF NOT EXISTS idea_events_idea ON idea_events(idea_id, at);
            """)
            conn.executescript(_LINKS_SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(idea_events)")}
            if "void_reason" not in columns:
                conn.execute("ALTER TABLE idea_events ADD COLUMN void_reason TEXT")
            for name in ("bar_time", "detected_at"):   # T-252: when the market did it / when core saw it
                if name not in columns:
                    conn.execute(f"ALTER TABLE idea_events ADD COLUMN {name} TEXT")
            for name in PROVENANCE_COLUMNS:   # T-365: which code / config / data produced it; quarantine flag
                if name not in columns:
                    conn.execute(f"ALTER TABLE idea_events ADD COLUMN {name} TEXT")
            if "rule_version" not in columns:   # T-828
                conn.execute("ALTER TABLE idea_events ADD COLUMN rule_version TEXT")
            if REDERIVED_COLUMN not in columns:   # T-1729
                conn.execute(f"ALTER TABLE idea_events ADD COLUMN {REDERIVED_COLUMN} TEXT")
            conn.executescript(_APPEND_ONLY_SCHEMA)   # T-498: after the additive columns above exist
            conn.executescript(_RULE_VERSION_SCHEMA)
            conn.executescript(_DERIVATION_SCHEMA)
            conn.executescript(_OWN_LEVELS_SCHEMA)
            conn.executescript(_EVIDENCE_SCHEMA)
            have = {row["name"] for row in conn.execute("PRAGMA table_info(idea_outcomes)")}
            for name, kind in OUTCOME_EXIT_COLUMNS:   # T-558: actual exit + labelled T1-exit counterfactual
                if name not in have:
                    conn.execute(f"ALTER TABLE idea_outcomes ADD COLUMN {name} {kind}")
            conn.executescript(_QUARANTINE_SCHEMA)
            conn.executescript(_NOTIFY_LOG_SCHEMA)
            conn.executescript(_ATTACH_SCHEMA)
            conn.executescript(_DIRECTION_SCHEMA)   # T-1353
            self._void_premature_expiries(conn)
            self._annotate_double_lifecycles(conn)
            if self.mode == "LIVE":
                self._quarantine_replayed(conn)
        if self.mode == "LIVE":   # 8 Oct 2026: keep the last VALID contract check (contract_validity.set_memory)
            from ideas import contract_validity
            contract_validity.set_memory(self)
        if self.mode == "LIVE":   # T-229 migration 2 (D4): the pre-today pending backlog lapses by the sweep's rule
            from ideas.ideas.monitor import MonitoringConfigError, migrate_backlog
            try:
                migrate_backlog(self)
            except MonitoringConfigError as exc:   # fail closed: nothing lapses on rules that cannot be read
                _log.warning("t229_backlog_lapse_skipped reason=%s", exc)

    def _void_premature_expiries(self, conn: sqlite3.Connection) -> int:
        """T-229 migration 3 (idempotent): void every IDEA_EXPIRED that has an ACTIVATED / NEW_IDEA of the same idea
        recorded after it, and lapse its still-pending inbox row with the same reason. Nothing is deleted."""
        rows = conn.execute("""SELECT e.event_id FROM idea_events e WHERE e.type='IDEA_EXPIRED' AND e.void_reason IS NULL
                               AND EXISTS (SELECT 1 FROM idea_events l WHERE l.idea_id=e.idea_id
                                           AND l.type IN ('ACTIVATED','NEW_IDEA') AND l.rowid > e.rowid)""").fetchall()
        for row in rows:
            conn.execute("UPDATE idea_events SET void_reason=? WHERE event_id=?", (PREMATURE_EXPIRY, row["event_id"]))
            self.inbox.lapse(row["event_id"], PREMATURE_EXPIRY, by="T-229 migration", conn=conn)
        if rows:
            Inbox.mark_migration(conn, "t229_void_premature_expiry", len(rows))
            _log.warning("t229_void_premature_expiry voided=%d", len(rows))
        return len(rows)

    def _annotate_double_lifecycles(self, conn: sqlite3.Connection) -> int:
        """T-252 migration (idempotent, append-only, as T-229 did for premature expiries): flag every idea whose stored
        events carry a second lifecycle (FT-08). Nothing is deleted or changed; consumers that count outcomes by idea
        id read the annotation and use only the events before the one it names."""
        rows = conn.execute("""SELECT idea_id, event_id, type, detail_json FROM idea_events
                               WHERE void_reason IS NULL ORDER BY idea_id, at, rowid""").fetchall()
        flagged = 0
        sequence: list[tuple[str, str, bool]] = []
        current = None

        def finish() -> None:
            nonlocal flagged
            start = second_lifecycle_start(sequence) if current is not None else None
            if start is None:
                return
            kind, event_id, _ = sequence[start]
            note = f"second lifecycle starts at {kind} {event_id}; count outcomes from the events before it"
            cursor = conn.execute("INSERT OR IGNORE INTO idea_annotations (idea_id, kind, note, created_at)"
                                  " VALUES (?,?,?,?)", (current, DOUBLE_LIFECYCLE, note,
                                                        clk.now().isoformat()))
            flagged += cursor.rowcount

        for row in rows:
            if row["idea_id"] != current:
                finish()
                current, sequence = row["idea_id"], []
            final = False
            if row["type"].startswith("TARGET_"):
                try:
                    final = bool(json.loads(row["detail_json"]).get("final"))
                except ValueError:
                    final = False
            sequence.append((row["type"], row["event_id"], final))
        finish()
        if flagged:
            Inbox.mark_migration(conn, "t252_double_lifecycle", flagged)
            _log.warning("t252_double_lifecycle flagged=%d", flagged)
        return flagged

    def _quarantine_replayed(self, conn: sqlite3.Connection) -> int:
        """T-365 migration (one-time, idempotent; nothing is deleted): mark live-store events that were not observed
        on their own session day as ``REPLAYED_INTO_LIVE`` (K-003: a live pass re-simulated past sessions).

        An event is replayed when the day core saw it (``detected_at``, else the inbox ``received_at`` of its alert) is
        later than the IST day of its bar (``bar_time``, else ``at``); every IDEAS inbox row whose ``event_at`` day is
        before its ``received_at`` day is replayed too. An idea is quarantined when its first event is replayed, or
        when none of its events has any detection time and the idea was written (``updated_at``) after its session.
        A quarantined idea's events are all marked. Pending inbox rows of marked events are lapsed (reversible)."""
        if conn.execute("SELECT 1 FROM provenance_migrations WHERE name=?", (QUARANTINE_MIGRATION,)).fetchone():
            return 0
        received = {r["event_id"]: (r["event_at"], r["received_at"]) for r in conn.execute(
            "SELECT event_id, event_at, received_at FROM notification_inbox WHERE source='IDEAS'")}
        events = conn.execute("SELECT event_id, idea_id, at, bar_time, detected_at FROM idea_events"
                              " WHERE provenance IS NULL ORDER BY idea_id, rowid").fetchall()
        marked_events: set[str] = set()
        first: dict[str, str] = {}
        seen_any: set[str] = set()
        for e in events:
            first.setdefault(e["idea_id"], e["event_id"])
            seen = e["detected_at"] or (received.get(e["event_id"]) or (None, None))[1]
            if seen:
                seen_any.add(e["idea_id"])
            if seen and _ist_day(seen) and _ist_day(e["bar_time"] or e["at"]) and \
                    _ist_day(seen) > _ist_day(e["bar_time"] or e["at"]):
                marked_events.add(e["event_id"])
        quarantined = {idea for idea, event_id in first.items() if event_id in marked_events}
        for row in conn.execute("SELECT idea_id, opened_session, updated_at FROM ideas"):
            if row["idea_id"] in first and row["idea_id"] not in seen_any and row["updated_at"] and \
                    row["opened_session"] and (_ist_day(row["updated_at"]) or "") > row["opened_session"]:
                quarantined.add(row["idea_id"])
        marked_events |= {e["event_id"] for e in events if e["idea_id"] in quarantined}
        inbox_rows = {event_id for event_id, (event_at, received_at) in received.items()
                      if event_at and received_at and _ist_day(event_at) and _ist_day(received_at)
                      and _ist_day(event_at) < _ist_day(received_at)}
        inbox_rows |= marked_events & set(received)
        now = clk.now().isoformat()
        from shared.observability.provenance import REPLAYED_INTO_LIVE
        for event_id in sorted(marked_events):
            conn.execute("UPDATE idea_events SET provenance=? WHERE event_id=? AND provenance IS NULL",
                         (REPLAYED_INTO_LIVE, event_id))
        for idea_id in sorted(quarantined):
            conn.execute("INSERT OR IGNORE INTO idea_quarantine (idea_id, provenance, reason, marked_at)"
                         " VALUES (?,?,?,?)", (idea_id, REPLAYED_INTO_LIVE,
                                               "first seen after its session day (re-simulated by a live pass)", now))
        for event_id in sorted(inbox_rows):
            conn.execute("UPDATE notification_inbox SET provenance=? WHERE event_id=?", (REPLAYED_INTO_LIVE, event_id))
            self.inbox.lapse(event_id, "replayed into live: event seen after its session day (T-365)",
                             by="T-365 migration", conn=conn)
        count = len(marked_events) + len(inbox_rows - marked_events)
        conn.execute("INSERT OR IGNORE INTO provenance_migrations (name, applied_at, rows) VALUES (?,?,?)",
                     (QUARANTINE_MIGRATION, now, count))   # one-time marker (also when nothing was marked)
        if count:
            Inbox.mark_migration(conn, QUARANTINE_MIGRATION, count)
        if marked_events or inbox_rows:
            _log.warning("t365_quarantine events=%d ideas=%d inbox=%d", len(marked_events), len(quarantined),
                         len(inbox_rows))
        return len(marked_events)

    def quarantined_ids(self, conn: sqlite3.Connection | None = None) -> set[str]:
        """Idea ids marked REPLAYED_INTO_LIVE (T-365)."""
        if conn is None:
            with self.connect() as own:
                return self.quarantined_ids(own)
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_quarantine'").fetchone():
            return set()
        return {r[0] for r in conn.execute("SELECT idea_id FROM idea_quarantine")}
