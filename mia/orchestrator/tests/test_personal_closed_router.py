"""GET /api/orchestrator/personal/closed: read-only pass-through of the Tracker's closed legs for the Review card."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator.personal_closed_router import build_router

BODY = {"as_of": "2026-10-08T06:00:00+00:00", "items": [
    {"id": "6403088057399cfd", "status": "CLOSED", "tradingsymbol": "NIFTY26O1322550PE", "closed_at": "2026-10-08T05:59:47+00:00",
     "anchor_entry": 192.0, "levels": {"stop": 139.0}, "risk_inputs": {"charges": 295.02}, "user_plan": None,
     "account": {"secret": "never passed on"}},
    {"id": "open1", "status": "OPEN", "closed_at": None},
    {"id": "old", "status": "CLOSED", "closed_at": "2026-10-07T09:00:00+00:00"}]}


def client(body=BODY, reason=None):
    async def fetch(_url):
        return body, reason
    app = FastAPI()
    app.include_router(build_router("http://127.0.0.1:8002", fetch=fetch,
                                    clock=lambda: datetime(2026, 10, 8, 10, 0, tzinfo=timezone.utc)))
    return TestClient(app)


def test_closed_legs_of_the_day_only_listed_fields_and_plan_exit_from_config():
    d = client().get("/api/orchestrator/personal/closed").json()
    assert d["available"] is True and d["date"] == "2026-10-08" and [i["id"] for i in d["items"]] == ["6403088057399cfd"]
    item = d["items"][0]
    assert item["levels"]["stop"] == 139.0 and item["anchor_entry"] == 192.0 and item["risk_inputs"]["charges"] == 295.02
    assert "account" not in item
    assert d["plan_exit"]["last_exit_ist"] == "15:15" and d["plan_exit"]["source"].startswith("config/early_exit.yaml")
    assert [i["id"] for i in client().get("/api/orchestrator/personal/closed?date=2026-10-07").json()["items"]] == ["old"]


def test_tracker_unreachable_is_unavailable_with_the_reason_never_an_empty_clean_day():
    d = client(None, "Trade Tracker unreachable (ConnectError)").get("/api/orchestrator/personal/closed").json()
    assert d["available"] is False and d["items"] == [] and d["reason"] == "Trade Tracker unreachable (ConnectError)"
