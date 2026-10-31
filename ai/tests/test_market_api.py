import json

import httpx
import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.intelligence.contracts import IntelligenceResult
from aiad.storage.db import connect, migrate
from tests.test_intelligence_market import FIXTURE
from tests.test_mia_connector import NIFTY_CONTEXT

H = {"X-AIAD-Token": "tok"}
SECOND = {**FIXTURE, "decision_id": "second-decision", "decision": "NO_TRADE"}
TRADES = [{"trade_id": f"t{i}", "state": "TARGET_HIT" if i % 3 else "STOP_HIT", "direction": "CE",
           "pnl_points": 10.0 if i % 3 else -8.0} for i in range(12)]


def mia_handler(state):
    def handler(request):
        if state.get("down"):
            raise httpx.ConnectError("down: token=abc123abc123abc123")
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if path == "/api/ideas/nifty-context":
            return httpx.Response(200, json=state.get("context", NIFTY_CONTEXT))
        if path == "/api/ideas/history":
            return httpx.Response(200, json={"items": [FIXTURE, SECOND]})
        if path == "/api/ideas/paper-trades":
            return httpx.Response(200, json=state.get("trades", {"items": TRADES}))
        return httpx.Response(404)
    return handler


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "m.sqlite3"
    migrate(connect(db))
    state: dict = {}
    seen = []

    def fake_run(req, conn, **kw):
        seen.append(req)
        return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="ok",
                                  result={"summary": "ok"})

    monkeypatch.setattr(api_app, "run_intelligence", fake_run)
    app = create_app("tok", db_path=db, mia_url="http://127.0.0.1:8001",
                     mia_transport=httpx.MockTransport(mia_handler(state)))
    return TestClient(app, base_url="http://127.0.0.1:8766"), state, seen


def events(resp):
    return [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]


@pytest.mark.parametrize(("method", "path"), [("get", "/v1/market/status"), ("get", "/v1/market/decisions"),
                                              ("get", "/v1/market/analytics"), ("post", "/v1/market/explain")])
def test_market_endpoints_need_the_session_token_host_and_origin(env, method, path):
    client, _, _ = env
    call = getattr(client, method)
    assert call(path).status_code == 401
    assert call(path, headers={**H, "Origin": "http://evil.example"}).status_code == 403
    assert call(path, headers={**H, "Host": "evil.example"}).status_code == 403


def test_status_shows_the_connection_and_the_nifty_context_as_aiad_judges_it(env):
    client, _, _ = env
    body = client.get("/v1/market/status", headers=H).json()
    assert body["reachable"] is True and body["mia_url"] == "http://127.0.0.1:8001"
    c = body["nifty_context"]
    assert c["bias"] == "BULLISH" and c["close"] == 24512.35 and c["levels"]["nearest_resistance"] == 24600.0
    assert c["not_available"]["breadth"] == "not available"  # a field with no source is said so, never filled in
    assert c["data_quality"]["level"] == "STALE"  # as_of is old: judged in code against the real clock
    assert "decision" not in body and "access_token" not in json.dumps(body)


def test_status_when_mia_is_down_is_a_clean_unreachable_not_an_error(env):
    client, state, _ = env
    state["down"] = True
    body = client.get("/v1/market/status", headers=H).json()
    assert body["reachable"] is False and body["detail"] == "The ideas service is not reachable" and body["nifty_context"] is None
    assert "abc123" not in json.dumps(body)


def test_status_says_so_when_mia_has_no_context_yet(env):
    client, state, _ = env
    state["context"] = {"kind": "NIFTY_MARKET_CONTEXT", "available": False, "reason": "NO_CONTEXT_YET"}
    c = client.get("/v1/market/status", headers=H).json()["nifty_context"]
    assert c["available"] is False and c["reason"] == "NO_CONTEXT_YET" and c["bias"] is None


def test_status_reports_a_bad_context_without_failing(env):
    client, state, _ = env
    state["context"] = {"hello": "world"}
    body = client.get("/v1/market/status", headers=H).json()
    assert body["reachable"] is True and body["nifty_context"] is None and "not a valid NIFTY context" in body["nifty_context_error"]


def test_decisions_lists_recent_ones_and_validates_the_limit(env):
    client, _, _ = env
    got = client.get("/v1/market/decisions?limit=5", headers=H).json()["decisions"]
    assert [d["decision_id"] for d in got] == [FIXTURE["decision_id"], "second-decision"]
    assert client.get("/v1/market/decisions?limit=0", headers=H).status_code == 422
    assert client.get("/v1/market/decisions?limit=101", headers=H).status_code == 422


def test_analytics_are_deterministic_and_carry_sample_size_and_a_caveat(env):
    client, _, _ = env
    r = client.get("/v1/market/analytics", headers=H).json()
    assert r["overall"]["n_closed"] == 12 and r["records_pulled"] == 12 and r["records_unreadable"] == 0
    assert r["overall"]["wins"] == 8 and r["overall"]["losses"] == 4
    assert r["overall"]["reliability"]["label"] == "low" and "not a prediction" in r["note"]
    assert r["facts"]["trades_closed"] == 12 and any("12 trades" in w for w in r["warnings"])


def test_analytics_counts_unreadable_records_instead_of_hiding_them(env):
    client, state, _ = env
    state["trades"] = {"items": [*TRADES[:3], "junk", {"trade_id": "z", "lot_size": 0}]}
    r = client.get("/v1/market/analytics", headers=H).json()
    assert r["records_pulled"] == 3 and r["records_unreadable"] == 2


def test_analytics_surface_a_down_mia_and_a_down_tracker_as_502_with_safe_text(env):
    client, state, _ = env
    state["down"] = True
    r = client.get("/v1/market/analytics", headers=H)
    assert r.status_code == 502 and r.json()["detail"] == "The ideas service could not provide paper trades: The ideas service is not reachable" and "abc123" not in r.text
    state["down"] = False
    state["trades"] = {"status": "TRADE_TRACKER_UNAVAILABLE", "items": "x"}
    assert client.get("/v1/market/analytics", headers=H).status_code == 502


def test_explain_streams_stages_then_a_result_for_the_nifty_context(env):
    client, _, seen = env
    with client.stream("POST", "/v1/market/explain", json={}, headers=H) as r:
        ev = events(r)
    assert [e["type"] for e in ev] == ["stage", "stage", "result"]
    assert ev[0]["stage"] == "fetching" and ev[1]["stage"] == "analyzing"
    assert ev[2]["status"] == "ok" and ev[2]["advisory"] is True
    assert seen[0].domain == "market" and "decision" not in seen[0].context
    assert seen[0].context["direction"]["bias"] == "BULLISH" and seen[0].context["direction"]["breadth"] == "not available"


def test_explain_can_target_a_specific_decision_and_reports_unknown_ones(env):
    client, _, seen = env
    with client.stream("POST", "/v1/market/explain", json={"decision_id": "second-decision"}, headers=H) as r:
        ev = events(r)
    assert ev[-1]["type"] == "result" and seen[0].context["decision_id"] == "second-decision"
    with client.stream("POST", "/v1/market/explain", json={"decision_id": "nope"}, headers=H) as r:
        gone = events(r)
    assert gone[-1]["code"] == "NOT_FOUND"


def test_explain_when_mia_is_down_is_an_error_event_and_makes_no_model_call(env):
    client, state, seen = env
    state["down"] = True
    with client.stream("POST", "/v1/market/explain", json={}, headers=H) as r:
        ev = events(r)
    assert ev[-1] == {"type": "error", "code": "MIA", "message": "The ideas service is not reachable"} and seen == []


def test_explain_validates_its_input(env):
    client, _, _ = env
    assert client.post("/v1/market/explain", json={"decision_id": ""}, headers=H).status_code == 422
    assert client.post("/v1/market/explain", json={"decision_id": "x" * 81}, headers=H).status_code == 422
    assert client.post("/v1/market/explain", json={"place_order": 1}, headers=H).status_code == 200  # extras ignored


def test_a_mia_url_that_points_at_the_internet_is_refused(tmp_path):
    db = tmp_path / "x.sqlite3"
    migrate(connect(db))
    client = TestClient(create_app("tok", db_path=db, mia_url="http://example.com"), base_url="http://127.0.0.1:8766")
    r = client.get("/v1/market/status", headers=H)
    assert r.status_code == 503 and r.json()["detail"] == "ideas service URL host must be localhost or a private IP address"
