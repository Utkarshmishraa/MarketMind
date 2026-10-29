"""T-2144 step 1 (owner 29 Oct: retire the old NIFTY decision engine): the engine routes nobody calls are deleted.

No web page, script, AIAD connector, scheduler or deploy check called these; the old GET /signals was also shadowed by
the signal gateway's own GET /api/orchestrator/signals. /decision and /history stay (AIAD and the server read them),
and the frozen-evidence reads stay (owner runbook, after the close).
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.tests.test_runtime import make_settings

RETIRED = {
    ("POST", "/api/orchestrator/replay/kite"),
    ("POST", "/api/orchestrator/replay/day"),
    ("POST", "/api/orchestrator/refresh"),
    ("GET", "/api/orchestrator/setup"),
    ("GET", "/api/orchestrator/explanation/{decision_id}"),
    ("GET", "/api/orchestrator/explanation/{decision_id}/ai"),
}
KEPT = {
    ("GET", "/api/orchestrator/decision"),
    ("GET", "/api/orchestrator/history"),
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


def test_risk_config_and_day_meter_live_with_the_idea_risk_gate():
    """T-2144 step 1b: risk.yaml's one path and the ADVISORY day meter belong to the idea risk gate; the old NIFTY
    RiskEngine keeps no copy (no shim)."""
    from orchestrator import alert_budget, risk
    from orchestrator.ideas import picks, risk_gate
    assert risk_gate.RISK_CONFIG.name == "risk.yaml" and risk_gate.RISK_CONFIG.is_file()
    assert picks.RISK_CONFIG is alert_budget.RISK_CONFIG is risk_gate.RISK_CONFIG
    assert not hasattr(risk, "_RISK_CONFIG") and not hasattr(risk, "DailyStats")
    assert not {"risk_today", "sync_daily_state", "daily_stats"} & set(dir(risk.RiskEngine))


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
    from orchestrator.ideas.regime import RegimeEvidence, classify_regime   # noqa: F401
    assert importlib.util.find_spec("orchestrator.regime") is None
