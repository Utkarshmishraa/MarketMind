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


def test_outbox_and_tracker_events_wait_for_approval_and_forwarding_switch(tmp_path, monkeypatch):
    settings = replace(make_settings(tmp_path / "orchestrator.sqlite3", insight=False),
                       notification_service_url="http://notifier.test", trading_mode="PAPER")
    repo = Repository(settings.database_path)
    repo.initialize()
    watch = {"event_id": "forecast-1:WATCH_CE", "forecast_id": "forecast-1", "decision": "WATCH_CE", "mode": "PAPER",
             "event_timestamp": "2026-10-01T05:30:00+00:00", "instrument": "NIFTY", "data_confidence": "HIGH",
             "setup": {"watch_level": 25000, "entry_trigger": 25050, "invalidation": 24950}}
    with repo.connect() as conn:
        conn.execute("INSERT INTO delivery_outbox(event_id,payload_json) VALUES (?,?)", (watch["event_id"], json.dumps(watch)))
    posted = []

    async def fake_post(self, url, *args, **kwargs):
        posted.append(url)
        return httpx.Response(200, json={"status": "accepted"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    with TestClient(create_app(settings, repo)) as client:
        item = wait_for(lambda: next((i for i in client.get("/api/orchestrator/inbox").json()["items"]
                                      if i["event_id"] == watch["event_id"]), None))
        assert item["status"] == "PENDING_APPROVAL" and item["source"] == "ORCHESTRATOR" and "WATCH CE" in item["message"]
        tracker_event = {"event_id": "trade-1:TARGET_1_HIT", "event_type": "TARGET_1_HIT", "mode": "PAPER",
                         "underlying": "NIFTY", "provider_symbol": "NFO:NIFTY26OCT25000CE",
                         "event_timestamp": "2026-10-01T06:00:00+00:00", "setup": {"entry": 100, "target_1": 120}}
        accepted = client.post("/api/orchestrator/inbox/events", json=tracker_event).json()
        assert accepted["inbox_status"] == "PENDING_APPROVAL"
        assert client.post("/api/orchestrator/inbox/events", json={**tracker_event, "mode": "ALERT"}).status_code == 409
        time.sleep(0.5)
        assert posted == []
        assert client.post(f"/api/orchestrator/inbox/{tracker_event['event_id']}/approve").json()["status"] == "APPROVED"
        wait_for(lambda: any(i["forward_status"] == "FORWARDING_DISABLED"
                             for i in client.get("/api/orchestrator/inbox").json()["items"]))
        assert posted == []
        monkeypatch.setenv("NOTIFICATION_FORWARDING_ENABLED", "true")
        # T-250 D5: switching forwarding on never sends an approval made before the switch-on moment ...
        wait_for(lambda: any(i["forward_status"] == "NOT_FORWARDED_STALE"
                             for i in client.get("/api/orchestrator/inbox").json()["items"]))
        assert posted == []
        # ... only approvals made after it are forwarded.
        later = {**tracker_event, "event_id": "trade-2:TARGET_1_HIT"}
        assert client.post("/api/orchestrator/inbox/events", json=later).json()["inbox_status"] == "PENDING_APPROVAL"
        assert client.post(f"/api/orchestrator/inbox/{later['event_id']}/approve").json()["status"] == "APPROVED"
        wait_for(lambda: any(i["forward_status"] == "FORWARDED" for i in client.get("/api/orchestrator/inbox").json()["items"]))
        assert posted == ["http://notifier.test/api/telegram/alert"]
        pending = [i for i in client.get("/api/orchestrator/inbox").json()["items"] if i["status"] == "PENDING_APPROVAL"]
        assert [i["event_id"] for i in pending] == [watch["event_id"]]


def test_ideas_endpoints_without_a_scan(tmp_path):
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    with TestClient(create_app(settings)) as client:
        top = client.get("/api/orchestrator/ideas/top").json()
        assert top["buy"] == [] and top["sell"] == [] and top["mode"] == "LIVE"
        assert client.get("/api/orchestrator/ideas").json()["items"] == []
        assert client.get("/api/orchestrator/ideas", params={"mode": "bogus"}).status_code == 422
        assert "active" in client.get("/api/orchestrator/test-mode").json()
