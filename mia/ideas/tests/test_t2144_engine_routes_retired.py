"""T-2144 (owner 29 Oct: retire the old NIFTY decision engine): the engine and its routes are deleted.

Step 1: the routes nobody called (the old GET /signals was also shadowed by the signal gateway's own GET
/api/orchestrator/signals). Step 3: the engine itself; its live reads went with it (GET /decision: the engine's latest
output, /market/nifty and /breadth: its snapshots, /providers and the Insight indices cross-check: its provider rows).
The recorded decisions stay readable as stored evidence (/history, /history/latest, /evidence, the daily batch).
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.tests.test_runtime import make_settings

RETIRED = {
    ("POST", "/api/orchestrator/replay/kite"),
    ("POST", "/api/orchestrator/replay/day"),
    ("POST", "/api/orchestrator/refresh"),
    ("GET", "/api/orchestrator/setup"),
    ("GET", "/api/orchestrator/explanation/{decision_id}"),
    ("GET", "/api/orchestrator/explanation/{decision_id}/ai"),
    ("GET", "/api/orchestrator/decision"),
    ("GET", "/api/orchestrator/market/nifty"),
    ("GET", "/api/orchestrator/breadth"),
    ("GET", "/api/orchestrator/providers"),
    ("GET", "/api/providers/insight/market/indices"),
}
KEPT = {
    ("GET", "/api/orchestrator/history"),
    ("GET", "/api/orchestrator/history/latest"),
    ("GET", "/api/orchestrator/market/regime"),
    ("GET", "/api/orchestrator/nifty-context"),
    ("GET", "/api/orchestrator/evidence/{decision_id}"),
    ("GET", "/api/orchestrator/evidence/{decision_id}/image"),
}


def _app(tmp_path):
    return create_app(make_settings(tmp_path / "o.sqlite3", insight=False))


def _routes(app) -> set[tuple[str, str]]:
    from fastapi.routing import iter_route_contexts   # T-823: included routers are a tree
    return {(m, r.path) for r in iter_route_contexts(app.routes) if r.path for m in (r.methods or ())}


def test_retired_engine_routes_are_gone_and_called_routes_kept(tmp_path):
    routes = _routes(_app(tmp_path))
    assert not RETIRED & routes
    assert KEPT <= routes


def test_signals_get_answers_from_the_signal_gateway_only(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        body = client.get("/api/orchestrator/signals").json()
    assert "counts" in body and body["family_status"] == "UNPROVEN"   # the gateway's shape
    assert "technical" not in body and body.get("instrument") != "NIFTY"   # never the old engine snapshot


def test_status_risk_today_reads_the_day_meter(tmp_path):
    app = _app(tmp_path)
    with TestClient(app) as client:
        meter = app.state.day_risk
        meter.sync_daily_state({"trade_date": meter._today(), "trades_taken": 2, "consecutive_losses": 0,
                                "daily_loss_premium_points": 5.0, "daily_loss_rupees": 650.0})
        block = client.get("/api/orchestrator/status").json()["risk_today"]
    assert block["available"] is True and block["trades_taken"] == 2 and block["daily_loss_rupees"] == 650.0


def test_regime_classifier_lives_in_ideas():
    import importlib.util
    from ideas.ideas.regime import RegimeEvidence, classify_regime   # noqa: F401
    # T-2508 renamed the service folder to ideas: no `orchestrator` package at all, or (a leftover data folder making it a
    # namespace package on a machine) none with a regime module. find_spec of a dotted name raises when the parent is gone.
    assert importlib.util.find_spec("orchestrator") is None or importlib.util.find_spec("orchestrator.regime") is None
