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
