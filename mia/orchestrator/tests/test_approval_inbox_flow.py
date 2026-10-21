import json
import time
from dataclasses import replace

import httpx
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings


def wait_for(check, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError("condition not met in time")


def test_outbox_and_tracker_events_wait_for_approval_and_an_approval_is_never_forwarded(tmp_path, monkeypatch):
    """T-1183 (inverted from the old forwarding-switch test): the Desk has no forwarder. An approval is recorded only,
    the inbox reports no forwarding fields and nothing is posted anywhere."""
    settings = replace(make_settings(tmp_path / "orchestrator.sqlite3", insight=False), trading_mode="PAPER")
    repo = Repository(settings.database_path)
    repo.initialize()
    watch = {"event_id": "forecast-1:WATCH_CE", "forecast_id": "forecast-1", "decision": "WATCH_CE", "mode": "PAPER",
             "event_timestamp": "2026-10-01T05:30:00+00:00", "instrument": "NIFTY", "data_confidence": "HIGH",
             "setup": {"watch_level": 25000, "entry_trigger": 25050, "invalidation": 24950}}
    with repo.connect() as conn:
        conn.execute("INSERT INTO delivery_outbox(event_id,payload_json) VALUES (?,?)", (watch["event_id"], json.dumps(watch)))
    posted = []

    async def fake_post(self, url, *args, **kwargs):
        posted.append(str(url))
        return httpx.Response(200, json={"status": "accepted"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    with TestClient(create_app(settings, repo)) as client:
        inbox = lambda: client.get("/api/orchestrator/inbox").json()  # noqa: E731
        item = wait_for(lambda: next((i for i in inbox()["items"] if i["event_id"] == watch["event_id"]), None))
        assert item["status"] == "PENDING_APPROVAL" and item["source"] == "ORCHESTRATOR" and "WATCH CE" in item["message"]
        assert "forwarding_enabled" not in inbox()
        tracker_event = {"event_id": "trade-1:TARGET_1_HIT", "event_type": "TARGET_1_HIT", "mode": "PAPER",
                         "underlying": "NIFTY", "provider_symbol": "NFO:NIFTY26OCT25000CE",
                         "event_timestamp": "2026-10-01T06:00:00+00:00", "setup": {"entry": 100, "target_1": 120}}
        accepted = client.post("/api/orchestrator/inbox/events", json=tracker_event).json()
        assert accepted["inbox_status"] == "PENDING_APPROVAL"
        assert client.post("/api/orchestrator/inbox/events", json={**tracker_event, "mode": "ALERT"}).status_code == 409
        approved = client.post(f"/api/orchestrator/inbox/{tracker_event['event_id']}/approve").json()
        assert approved["status"] == "APPROVED" and "forward_status" not in approved
        assert "forward_approved" not in app_workers(client)
        row = next(i for i in inbox()["items"] if i["event_id"] == tracker_event["event_id"])
        assert "forward_status" not in row and "forwarded_at" not in row
        pending = [i for i in inbox()["items"] if i["status"] == "PENDING_APPROVAL"]
        assert [i["event_id"] for i in pending] == [watch["event_id"]]
    assert not [u for u in posted if "telegram" in u or "notif" in u or ":8003" in u], posted


def app_workers(client) -> set[str]:
    return set(client.app.state.supervisor.states())


def test_ideas_endpoints_without_a_scan(tmp_path):
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    with TestClient(create_app(settings)) as client:
        top = client.get("/api/orchestrator/ideas/top").json()
        assert top["buy"] == [] and top["sell"] == [] and top["mode"] == "LIVE"
        assert client.get("/api/orchestrator/ideas").json()["items"] == []
        assert client.get("/api/orchestrator/ideas", params={"mode": "bogus"}).status_code == 422
        assert "active" in client.get("/api/orchestrator/test-mode").json()
