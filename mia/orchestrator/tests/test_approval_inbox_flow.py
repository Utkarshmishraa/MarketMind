
import httpx
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings


def test_tracker_events_wait_for_approval_and_an_approval_is_never_forwarded(tmp_path, monkeypatch):
    """T-1183 (inverted from the old forwarding-switch test): the Desk has no forwarder. An approval is recorded only,
    the inbox reports no forwarding fields and nothing is posted anywhere. T-2122: the NIFTY decision outbox and its
    delivery loop are deleted (no decision carries a trading mode, so nothing ever filled it)."""
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    repo = Repository(settings.database_path)
    repo.initialize()
    posted = []

    async def fake_post(self, url, *args, **kwargs):
        posted.append(str(url))
        return httpx.Response(200, json={"status": "accepted"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    with TestClient(create_app(settings, repo)) as client:
        inbox = lambda: client.get("/api/orchestrator/inbox").json()  # noqa: E731
        assert "forwarding_enabled" not in inbox()
        assert not {"deliver_outbox", "deliver_handoffs"} & app_workers(client)
        tracker_event = {"event_id": "trade-1:TARGET_1_HIT", "event_type": "TARGET_1_HIT", "mode": "PAPER",
                         "underlying": "NIFTY", "provider_symbol": "NFO:NIFTY26OCT25000CE",
                         "event_timestamp": "2026-10-01T06:00:00+00:00", "setup": {"entry": 100, "target_1": 120}}
        accepted = client.post("/api/orchestrator/inbox/events", json=tracker_event).json()
        assert accepted["inbox_status"] == "PENDING_APPROVAL"
        assert client.post("/api/orchestrator/inbox/events", json={**tracker_event, "mode": "ALERT"}).status_code == 409
        # T-2134: no SHADOW skip any more (old code answered "skipped" to any event labelled SHADOW: a mode nobody sends)
        shadow = {**tracker_event, "event_id": "trade-2:TARGET_1_HIT", "mode": "SHADOW"}
        assert client.post("/api/orchestrator/inbox/events", json=shadow).json()["inbox_status"] == "PENDING_APPROVAL"
        assert client.post(f"/api/orchestrator/inbox/{shadow['event_id']}/reject").status_code == 200
        approved = client.post(f"/api/orchestrator/inbox/{tracker_event['event_id']}/approve").json()
        assert approved["status"] == "APPROVED" and "forward_status" not in approved
        assert "forward_approved" not in app_workers(client)
        row = next(i for i in inbox()["items"] if i["event_id"] == tracker_event["event_id"])
        assert "forward_status" not in row and "forwarded_at" not in row
        assert [i for i in inbox()["items"] if i["status"] == "PENDING_APPROVAL"] == []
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
