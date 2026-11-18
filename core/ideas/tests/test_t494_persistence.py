"""T-494: journal and alert evidence uses numbered SQLite migrations and survives restart."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from shared.observability.sqlite_migrations import user_version
from ideas.alert_acks import AlertAcks
from ideas.ideas import journal
from ideas.ideas.persistence_migrations import ensure_persistence_schema
from ideas.ideas.store import IdeaStore
from ideas.storage import Repository


def _tables(path):
    with sqlite3.connect(path) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_t494_orchestrator_migration_creates_t494_schema_on_empty_database(tmp_path):
    path = tmp_path / "orchestrator.sqlite3"

    result = ensure_persistence_schema(path)

    assert result.applied == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]   # T-3741: 16 per-alert book tape; T-3651: 15 alert fact log; T-3611: 14 alert news context; T-3554: 13 lifecycle episodes and sent messages; T-3549: 12 alert lifecycle; T-3503: 11 alert event client ref; T-3266: 10 options lane log; T-3111: 9 quiet log; T-911: + the alert service tables and backfill; T-1338: links basis; T-1579: card verdicts; T-1038: close kind; T-2591: trade assessment record; T-2040: index near misses
    assert user_version(sqlite3.connect(path)) == 16
    assert {"idea_alert_snapshots", "idea_marks", "idea_process_journal", "alert_acks",
            "alert_history", "alert_history_marks", "ui_prefs"} <= _tables(path)


def test_t494_orchestrator_migration_preserves_copy_shaped_legacy_rows(tmp_path):
    path = tmp_path / "copy-shaped-orchestrator.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE idea_alert_snapshots (
              event_id TEXT PRIMARY KEY, idea_id TEXT NOT NULL, mode TEXT NOT NULL, session TEXT, event_type TEXT,
              received_at TEXT, first_shown_at TEXT NOT NULL, idea_price REAL, bid REAL, ask REAL, ltp REAL,
              spread_pct REAL, quote_as_of TEXT, quote_source TEXT, quote_verdict TEXT, quote_missing_reason TEXT);
            INSERT INTO idea_alert_snapshots(event_id, idea_id, mode, first_shown_at)
              VALUES ('event-1', 'idea-1', 'LIVE', '2026-10-17T04:00:00+00:00');
            CREATE TABLE alert_acks (
              id INTEGER PRIMARY KEY AUTOINCREMENT, alert_key TEXT NOT NULL, symbol TEXT NOT NULL DEFAULT '',
              kind TEXT NOT NULL DEFAULT '', action TEXT NOT NULL CHECK (action IN ('ACK','SNOOZE')),
              acked_at TEXT NOT NULL, snooze_until TEXT, by TEXT NOT NULL DEFAULT 'operator',
              source TEXT NOT NULL DEFAULT 'dashboard');
            INSERT INTO alert_acks(alert_key, action, acked_at) VALUES ('event-1', 'ACK', '2026-10-17T04:01:00+00:00');
        """)

    result = ensure_persistence_schema(path)

    assert result.applied == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]   # T-3741: 16 per-alert book tape; T-3651: 15 alert fact log; T-3611: 14 alert news context; T-3554: 13 lifecycle episodes and sent messages; T-3549: 12 alert lifecycle; T-3503: 11 alert event client ref; T-3266: 10 options lane log; T-3111: 9 quiet log; T-911: + the alert service tables and backfill; T-1338: links basis; T-1579: card verdicts; T-1038: close kind; T-2591: trade assessment record; T-2040: index near misses
    assert result.backup_path
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT idea_id, first_shown_at FROM idea_alert_snapshots").fetchone() == (
            "idea-1", "2026-10-17T04:00:00+00:00")
        assert conn.execute("SELECT alert_key, acked_at FROM alert_acks").fetchone() == (
            "event-1", "2026-10-17T04:01:00+00:00")
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 16


def test_t494_journal_and_first_shown_fact_read_after_store_restart(tmp_path):
    path = tmp_path / "journal-restart.sqlite3"
    first = IdeaStore(path, "REPLAY")
    first.initialize()
    first.inbox.accept(event_id="event-1", source="REPLAY", category="OPTION_IDEA", title="SIMULATED idea",
                       message="SIMULATED fixture", event_at="2026-10-17T04:00:00+00:00",
                       payload={"idea_id": "idea-1", "event_type": "ACTIVATED"})
    shown = datetime(2026, 10, 17, 4, 0, 5, tzinfo=timezone.utc)
    assert journal.record_first_shown(first, {"event_id": "event-1", "payload": {"idea_id": "idea-1"}}, shown)
    with first.connect() as conn:
        conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session, "
                     "entry_at, updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("idea-1", "REPLAY", "OPTION", "NIFTY", "BUY", "SIMULATED", "OPTION", "ACTIVE",
                      "2026-10-17", shown.isoformat(), shown.isoformat(), '{"idea_id":"idea-1"}'))
    journal.add_process_entry(first, "idea-1", followed_plan=True, note="SIMULATED process note")

    restarted = IdeaStore(path, "REPLAY")
    restarted.initialize()
    result = journal.load(restarted, ["idea-1"], ["event-1"])["idea-1"]

    assert result["cards"][0]["first_shown_at"] == shown.isoformat()
    assert result["process"][0]["note"] == "SIMULATED process note"


def test_t494_acknowledgement_time_and_override_reason_read_after_restart(tmp_path):
    path = tmp_path / "alert-restart.sqlite3"
    now = datetime(2026, 10, 17, 4, 5, tzinfo=timezone.utc)
    store = IdeaStore(path, "REPLAY")
    store.initialize()
    store.inbox.accept(event_id="event-override", source="REPLAY", category="OPTION_IDEA", title="SIMULATED idea",
                       message="SIMULATED fixture", event_at="2026-10-17T04:00:00+00:00",
                       payload={"idea_id": "idea-override", "event_type": "ACTIVATED"})
    store.inbox.decide("event-override", True, "OVERRIDE: SIMULATED fixture reason")
    ack = AlertAcks(Repository(path), clock=lambda: now).ack("event-override", kind="STOP_NEAR")

    restarted = IdeaStore(path, "REPLAY")
    restarted.initialize()
    item = journal.load(restarted, ["idea-override"], ["event-override"])["idea-override"]["cards"][0]
    ack_state = AlertAcks(Repository(path), clock=lambda: now).current(keys=["event-override"])["acks"]

    assert item["override"] is True
    assert item["override_reason"] == "OVERRIDE: SIMULATED fixture reason"
    assert ack["acked_at"] == now.isoformat()
    assert ack_state[0]["acked_at"] == now.isoformat()
