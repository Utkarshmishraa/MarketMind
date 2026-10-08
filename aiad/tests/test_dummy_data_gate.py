"""8 Oct 2026 (live-demo rule): the AIAD Trade desk never shows replay / TEST ideas while the market is live.

AIAD asks MIA's /test-mode (one owner of the answer). Market live, MIA unreachable or an odd answer: replay is refused
(HTTP 409 with the reason) and the web Replay (TEST) option is disabled; outside market hours it works, labelled TEST.
SIMULATED data only."""
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from aiad.api import test_gate
from aiad.api.app import create_app
from aiad.storage.db import connect, migrate

H = {"X-AIAD-Token": "tok"}
LIVE = {"enabled": True, "active": False, "available": False, "market_live": True, "reason": "MARKET_SESSION_LIVE",
        "disabled_reason": "TEST data is off while the market session is live.", "label": "TEST / HISTORICAL REPLAY"}
CLOSED = {"enabled": True, "active": True, "available": True, "market_live": False, "reason": "ENABLED",
          "disabled_reason": None, "label": "TEST / HISTORICAL REPLAY"}
WEB = Path(__file__).resolve().parents[1] / "apps" / "web"


def make_client(tmp_path, test_mode, seen):
    def mia(request):
        seen.append((request.url.path, dict(request.url.params)))
        if request.url.path == "/api/orchestrator/test-mode":
            return httpx.Response(200, json=test_mode) if test_mode is not None else httpx.Response(500)
        if request.url.path == "/api/orchestrator/ideas":
            return httpx.Response(200, json={"items": [], "test": request.url.params.get("mode") == "replay"})
        if request.url.path == "/api/orchestrator/history":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(404)
    db = tmp_path / "d.sqlite3"
    migrate(connect(db))
    app = create_app("tok", db_path=db, mia_url="http://127.0.0.1:8001", mia_transport=httpx.MockTransport(mia))
    return TestClient(app, base_url="http://127.0.0.1:8766")


def test_gate_fails_closed():
    assert test_gate.gate(None)["available"] is False
    assert test_gate.gate("x")["available"] is False
    assert test_gate.gate({"enabled": True, "active": False})["available"] is False   # enabled alone is never enough
    assert test_gate.gate(LIVE) == {"available": False, "market_live": True, "label": "TEST / HISTORICAL REPLAY",
                                    "reason": "TEST data is off while the market session is live."}
    assert test_gate.gate(CLOSED)["available"] is True


@pytest.mark.parametrize("status", [LIVE, None])
def test_replay_refused_while_market_live_or_unknown(tmp_path, status):
    seen = []
    c = make_client(tmp_path, status, seen)
    gate = c.get("/v1/market/test-mode", headers=H).json()
    assert gate["available"] is False and gate["reason"]
    r = c.get("/v1/market/desk?mode=replay&session=2026-10-08", headers=H)
    assert r.status_code == 409 and r.json()["detail"] == gate["reason"]
    r = c.post("/v1/market/ask", headers=H, json={"question": "What happened?", "mode": "replay", "session": "2026-10-08"})
    assert r.status_code == 409
    assert not [p for p in seen if p[0] == "/api/orchestrator/ideas" and p[1].get("mode") == "replay"]   # never fetched
    assert c.get("/v1/market/desk?mode=live&session=2026-10-08", headers=H).status_code == 200      # live untouched


def test_replay_allowed_outside_market_hours(tmp_path):
    seen = []
    c = make_client(tmp_path, CLOSED, seen)
    assert c.get("/v1/market/test-mode", headers=H).json()["available"] is True
    r = c.get("/v1/market/desk?mode=replay&session=2026-10-07", headers=H)
    assert r.status_code == 200 and r.json()["mode"] == "replay"


def test_web_trade_desk_disables_replay_in_market_hours_and_labels_test():
    src = (WEB / "components" / "TradeDesk.tsx").read_text(encoding="utf-8")
    assert 'getJSON<TestGate>("/api/aiad/market/test-mode")' in src
    assert '<option value="replay" disabled={!testGate.available}' in src
    assert 'if (!testGate.available && mode === "replay") setMode("live");' in src
    assert "<strong>TEST DATA</strong>" in src
    route = (WEB / "app" / "api" / "aiad" / "[...path]" / "route.ts").read_text(encoding="utf-8")
    assert '"market/test-mode"' in route
