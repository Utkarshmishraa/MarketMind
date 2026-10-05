"""T-222 (F-05-5, F-05-9): outbox delivery never blocks on one rejected event; shutdown awaits every worker.

The approval inbox is a mock transport; no request reaches a live Orchestrator."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from trade_tracker.api import create_app
from trade_tracker.outbox import deliver_pending, max_attempts
from trade_tracker.storage import TradeRepository

URL = "http://localhost:8001/api/orchestrator/inbox/events"
NOW = datetime(2026, 10, 5, 5, 0, tzinfo=timezone.utc)


def repo_with_events(tmp_path, *event_ids) -> TradeRepository:
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    with repo.connect() as conn:
        for event_id in event_ids:
            event = {"event_id": event_id, "event_type": "TARGET_HIT", "mode": "PAPER", "kind": "EQUITY",
                     "instrument": "SIMTEST", "event_timestamp": NOW.isoformat()}
            conn.execute("INSERT INTO notification_outbox(event_id,payload) VALUES (?,?)", (event_id, json.dumps(event)))
    return repo


class Inbox:
    """Answers per event_id; anything not listed is accepted."""

    def __init__(self, answers=None, default=None):
        self.answers, self.default, self.seen = answers or {}, default, []

    def handler(self, request: httpx.Request) -> httpx.Response:
        event_id = json.loads(request.content)["event_id"]
        self.seen.append(event_id)
        answer = self.answers.get(event_id, self.default)
        if isinstance(answer, Exception):
            raise answer
        return answer or httpx.Response(200, json={"status": "accepted", "event_id": event_id})


async def deliver(repo, inbox, limit=3):
    async with httpx.AsyncClient(transport=httpx.MockTransport(inbox.handler)) as client:
        return await deliver_pending(repo, client, URL, limit, NOW)


def pending_ids(repo):
    return [e["event_id"] for e in repo.pending_notifications()]


@pytest.mark.asyncio
async def test_rejected_event_does_not_block_and_fails_after_n_attempts(tmp_path):
    repo = repo_with_events(tmp_path, "bad", "good-1")
    inbox = Inbox({"bad": httpx.Response(409, json={"detail": "event_id reused with different data"})})

    counts = await deliver(repo, inbox)
    assert counts["accepted"] == 1 and counts["rejected"] == 1
    assert pending_ids(repo) == ["bad"]  # good-1 delivered although 'bad' is first in the queue

    await deliver(repo, inbox)
    assert pending_ids(repo) == ["bad"]
    counts = await deliver(repo, inbox)
    assert counts["failed"] == 1 and pending_ids(repo) == []

    status = repo.outbox_status()
    assert status["counts"] == {"PENDING": 0, "ACCEPTED": 1, "SKIPPED": 0, "FAILED": 1}
    (failed,) = status["failed"]
    assert failed["event_id"] == "bad" and failed["attempts"] == 3
    assert failed["reason"].startswith("HTTP 409") and "reused" in failed["reason"]

    # Later events keep flowing; the failed one is not retried.
    with repo.connect() as conn:
        conn.execute("INSERT INTO notification_outbox(event_id,payload) VALUES (?,?)",
                     ("good-2", json.dumps({"event_id": "good-2"})))
    inbox.seen.clear()
    await deliver(repo, inbox)
    assert inbox.seen == ["good-2"] and pending_ids(repo) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"),
                                    httpx.Response(503), httpx.Response(429)])
async def test_outage_is_not_counted_against_events(tmp_path, answer):
    repo = repo_with_events(tmp_path, "a", "b")
    inbox = Inbox(default=answer)
    for _ in range(10):
        counts = await deliver(repo, inbox)
        assert counts["transient"] == 1
    assert pending_ids(repo) == ["a", "b"]
    assert repo.outbox_status()["counts"]["FAILED"] == 0
    assert inbox.seen == ["a"] * 10  # the round stops at the outage instead of hammering every event
    with repo.connect() as conn:
        assert conn.execute("SELECT MAX(attempts) FROM notification_outbox").fetchone()[0] == 0


@pytest.mark.asyncio
async def test_skipped_is_final_and_unexpected_status_counts_as_rejection(tmp_path):
    repo = repo_with_events(tmp_path, "shadow", "odd")
    inbox = Inbox({"shadow": httpx.Response(200, json={"status": "skipped", "reason": "SHADOW mode events"}),
                   "odd": httpx.Response(200, json={"status": "maybe"})})
    counts = await deliver(repo, inbox)
    assert counts["skipped"] == 1 and counts["rejected"] == 1
    assert pending_ids(repo) == ["odd"]
    assert repo.outbox_status()["counts"]["SKIPPED"] == 1
    with repo.connect() as conn:
        row = conn.execute("SELECT * FROM notification_outbox WHERE event_id='shadow'").fetchone()
        assert row["delivered"] == 1 and row["outcome"] == "SKIPPED" and "SHADOW" in row["last_error"]
        odd = conn.execute("SELECT * FROM notification_outbox WHERE event_id='odd'").fetchone()
        assert odd["attempts"] == 1 and "maybe" in odd["last_error"]


def test_max_attempts_from_env(monkeypatch):
    monkeypatch.delenv("TRACKER_OUTBOX_MAX_ATTEMPTS", raising=False)
    assert max_attempts() == 5
    monkeypatch.setenv("TRACKER_OUTBOX_MAX_ATTEMPTS", "2")
    assert max_attempts() == 2
    monkeypatch.setenv("TRACKER_OUTBOX_MAX_ATTEMPTS", "0")
    assert max_attempts() == 1
    monkeypatch.setenv("TRACKER_OUTBOX_MAX_ATTEMPTS", "x")
    assert max_attempts() == 5


def test_old_outbox_table_is_migrated_and_still_delivers(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    with repo.connect() as conn:  # the pre-T-222 table, with one undelivered and one delivered row
        conn.execute("CREATE TABLE notification_outbox (event_id TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                     "delivered INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO notification_outbox VALUES ('old-pending', '{\"event_id\":\"old-pending\"}', 0)")
        conn.execute("INSERT INTO notification_outbox VALUES ('old-done', '{\"event_id\":\"old-done\"}', 1)")
    repo.initialize()
    repo.initialize()  # idempotent
    assert pending_ids(repo) == ["old-pending"]
    assert repo.outbox_status()["counts"] == {"PENDING": 1, "ACCEPTED": 1, "SKIPPED": 0, "FAILED": 0}


def test_outbox_route_lists_failed_events(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACKER_OUTBOX_MAX_ATTEMPTS", "1")
    repo = repo_with_events(tmp_path, "bad")
    assert repo.record_notification_rejection("bad", "HTTP 422: invalid", max_attempts(), NOW) is True
    body = TestClient(create_app(repo)).get("/api/tracker/outbox").json()
    assert body["max_attempts"] == 1 and body["counts"]["FAILED"] == 1
    assert body["failed"][0]["event_id"] == "bad" and body["failed"][0]["reason"] == "HTTP 422: invalid"


def test_shutdown_awaits_the_personal_worker(tmp_path, monkeypatch):
    """F-05-9: the lifespan must await the cancelled personal worker, so its cleanup runs before the loop closes."""
    import trade_tracker.personal_trades as personal

    finished = []

    async def fake_worker(self):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            await asyncio.sleep(0.05)  # cleanup that needs the loop; skipped if the task is abandoned
            finished.append(True)
            raise

    monkeypatch.setattr(personal.PersonalTracker, "worker", fake_worker)
    monkeypatch.setenv("APPROVAL_INBOX_URL", "")  # no delivery attempts
    monkeypatch.setenv("ORCHESTRATOR_API_BASE_URL", "http://127.0.0.1:9")  # nothing tracked, so never called
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    with TestClient(create_app(repo)) as client:
        assert client.get("/api/tracker/status").json()["status"] == "ok"
    assert finished == [True]
