"""T-250 ADR-9: approval is one transaction that stores what the person saw."""
from __future__ import annotations

import sqlite3
import threading
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.inbox import Inbox
from orchestrator.tests.test_runtime import make_settings


def _inbox(tmp_path, test=False, status="PENDING_APPROVAL"):
    inbox = Inbox(tmp_path / "i.sqlite3", test=test)
    inbox.initialize()
    inbox.accept(event_id="e1", source="TRACKER", category="TRADE", title="t", message="m", payload={"entry": 100},
                 symbol="NIFTY", status=status)
    with inbox.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY)")
    return inbox


def _outbox_ids(inbox):
    with inbox.connect() as conn:
        return [r["id"] for r in conn.execute("SELECT id FROM outbox")]


def test_concurrent_approvals_exactly_one_wins(tmp_path):
    inbox = _inbox(tmp_path)
    results, barrier = [], threading.Barrier(8)

    def attempt(i):
        barrier.wait()
        try:
            inbox.decide("e1", True, f"n{i}", snapshot={"by": i},
                         extra=lambda conn, i=i: conn.execute("INSERT INTO outbox VALUES (?)", (f"o{i}",)))
            results.append("won")
        except ValueError as exc:
            results.append(str(exc))
    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("won") == 1 and all(r == "Already APPROVED" for r in results if r != "won")
    item = inbox.get("e1")
    assert item["status"] == "APPROVED" and len(item["history"]) == 1
    winner = item["decision_snapshot"]["by"]
    assert _outbox_ids(inbox) == [f"o{winner}"]           # exactly the winner's snapshot and outbox row


def test_a_crash_between_steps_leaves_no_partial_state(tmp_path):
    inbox = _inbox(tmp_path)

    def broken(conn):
        conn.execute("INSERT INTO outbox VALUES ('o1')")
        raise RuntimeError("crash after the outbox write")
    with pytest.raises(RuntimeError):
        inbox.decide("e1", True, "n", snapshot={"x": 1}, extra=broken)
    item = inbox.get("e1")
    assert item["status"] == "PENDING_APPROVAL" and item["decision_snapshot"] is None and item["history"] == []
    assert item["decided_at"] is None and _outbox_ids(inbox) == []
    done = inbox.decide("e1", True, "retry", snapshot={"x": 2},
                        extra=lambda conn: conn.execute("INSERT INTO outbox VALUES ('o1')"))
    assert done["status"] == "APPROVED" and done["decision_snapshot"] == {"x": 2} and _outbox_ids(inbox) == ["o1"]


def test_t487_amend_adds_the_link_id_but_never_rewrites_what_was_seen(tmp_path):
    inbox = _inbox(tmp_path)
    assert inbox.amend_snapshot("e1", {"link_id": "L1"}) is False          # nothing decided yet: no snapshot to amend
    inbox.decide("e1", True, "n", snapshot={"risk_gate": {"verdict": "PASS"}, "link_id": None})
    assert inbox.amend_snapshot("e1", {"link_id": "L9", "risk_gate": {"verdict": "BLOCK"}, "extra": 1}) is True
    snap = inbox.get("e1")["decision_snapshot"]
    assert snap == {"risk_gate": {"verdict": "PASS"}, "link_id": None, "extra": 1}   # existing keys untouched
    assert inbox.amend_snapshot("missing", {"link_id": "x"}) is False


def test_status_predicate_and_override_cases_are_unchanged(tmp_path):
    inbox = _inbox(tmp_path, status="HELD_BACKTEST")
    with pytest.raises(ValueError, match="Already HELD_BACKTEST"):
        inbox.decide("e1", True)                                  # held: not approvable without the override flag
    approved = inbox.decide("e1", True, "override", also_from="HELD_BACKTEST")
    assert approved["status"] == "APPROVED" and approved["decision_snapshot"] is None
    with pytest.raises(ValueError, match="Already APPROVED"):
        inbox.decide("e1", True, also_from="HELD_BACKTEST")       # the extra source status never re-opens a decided row
    with pytest.raises(KeyError):
        inbox.decide("missing", True)
    alert = Inbox(tmp_path / "a.sqlite3")
    alert.initialize()
    alert.accept(event_id="p1", source="TRACKER", category="PERSONAL_TRADE", title="t", message="m", payload={},
                 status="ALERT_ONLY")
    with pytest.raises(ValueError, match="Already ALERT_ONLY"):
        alert.decide("p1", True)


def test_reject_and_test_inbox_behave_as_before(tmp_path):
    inbox = _inbox(tmp_path)
    rejected = inbox.decide("e1", False, "no")
    assert rejected["status"] == "REJECTED" and rejected["forward_status"] == "NOT_FORWARDED"
    other = Inbox(tmp_path / "t.sqlite3", test=True)
    other.initialize()
    other.accept(event_id="e2", source="TRACKER", category="TRADE", title="t", message="m", payload={})
    assert other.decide("e2", True)["forward_status"] == "TEST_NEVER_FORWARDED"


def test_migration_is_idempotent_and_adds_the_column_to_a_legacy_table(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, event_at TEXT,
        source TEXT NOT NULL, category TEXT NOT NULL, symbol TEXT, test INTEGER NOT NULL, title TEXT NOT NULL,
        message TEXT NOT NULL, payload_json TEXT NOT NULL, status TEXT NOT NULL, decided_at TEXT, decision_note TEXT,
        forwarded_at TEXT, forward_status TEXT)""")
    conn.execute("INSERT INTO notification_inbox (event_id, received_at, source, category, test, title, message,"
                 " payload_json, status) VALUES ('old','2026-10-01T00:00:00+00:00','TRACKER','TRADE',0,'t','m','{}','APPROVED')")
    conn.commit()
    conn.close()
    inbox = Inbox(path)
    inbox.initialize()
    inbox.initialize()
    assert inbox.get("old")["status"] == "APPROVED" and inbox.get("old")["decision_snapshot"] is None


def test_api_approval_stores_the_snapshot_that_matches_the_response(tmp_path):
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trading_mode="PAPER")
    event = {"event_id": "trade-9:TARGET_1_HIT", "event_type": "TARGET_1_HIT", "mode": "PAPER", "underlying": "NIFTY",
             "provider_symbol": "NFO:NIFTY26OCT25000CE", "event_timestamp": "2026-10-01T06:00:00+00:00",
             "setup": {"entry": 100, "target_1": 120}, "entry": 100, "stop": 90, "targets": [120, 130]}
    with TestClient(create_app(settings)) as client:
        assert client.post("/api/orchestrator/inbox/events", json=event).json()["inbox_status"] == "PENDING_APPROVAL"
        approved = client.post(f"/api/orchestrator/inbox/{event['event_id']}/approve").json()
        stored = client.get("/api/orchestrator/inbox", params={"limit": 50}).json()["items"]
        again = client.post(f"/api/orchestrator/inbox/{event['event_id']}/approve")
        missing = client.post("/api/orchestrator/inbox/nope/approve")
    row = next(i for i in stored if i["event_id"] == event["event_id"])
    snap = approved["decision_snapshot"]
    assert approved["status"] == "APPROVED" and snap == row["decision_snapshot"]
    assert snap["levels"]["entry"] == 100 and snap["levels"]["stop"] == 90 and snap["levels"]["targets"] == [120, 130]
    assert snap["risk_gate"]["verdict"] == "N/A" and snap["card"]["message"] == approved["message"]
    assert again.status_code == 409 and missing.status_code == 404
