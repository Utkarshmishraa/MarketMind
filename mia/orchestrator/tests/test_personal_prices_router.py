"""The desk's live-price pass-through: only price fields, loopback only, 503 when the Tracker is unreachable."""
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator.personal_prices_router import build_router


def app_with(handler, url="http://127.0.0.1:8002"):
    app = FastAPI()
    app.include_router(build_router(url, transport=httpx.MockTransport(handler)))
    return TestClient(app)


def test_passes_only_price_fields_and_the_alert_sequence():
    def handler(request):
        assert request.url.path == "/api/tracker/personal/prices"
        return httpx.Response(200, json={"as_of": "t", "alert_seq": 41, "quote": {"state": "LIVE", "source": "KITE_WS",
                                                                                  "label": "live · Kite stream"},
                                         "items": [{"id": "p1", "ltp": 167.15, "source": "KITE_WS_TICK", "age_seconds": 0.4,
                                                    "delayed": False, "pnl": 1200.0, "fills": ["secret-ish"]}]})
    body = app_with(handler).get("/api/orchestrator/personal/prices").json()
    assert body["alert_seq"] == 41 and body["quote"]["source"] == "KITE_WS"
    assert body["items"][0]["ltp"] == 167.15 and "fills" not in body["items"][0]


def test_unreachable_or_non_loopback_tracker_is_503():
    def down(request):
        raise httpx.ConnectError("down")
    assert app_with(down).get("/api/orchestrator/personal/prices").status_code == 503
    assert app_with(down, url="http://10.0.0.5:8002").get("/api/orchestrator/personal/prices").status_code == 503
