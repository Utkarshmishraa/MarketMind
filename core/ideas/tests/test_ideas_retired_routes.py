"""The ideas service's retired routes stay gone and its called routes stay (one file per behaviour; merged 17 Nov 2026
from the ticket files of T-2144 and T-3266).

* T-2144 (owner 29 Oct: retire the old NIFTY decision engine): the engine, its routes and its live reads are deleted;
  the recorded decisions stay readable as stored evidence (/history, /evidence). T-3501: GET /history/latest is retired.
* T-3266 round 2 (owner 8 Nov 2026): the reads only the old Desk made are deleted (Desk AI ask / debrief, the Desk
  watch, picks, observed board, session outcomes, NIFTY card, family evidence, the ideas config read); their kept
  services still run. Owner 9 Nov 2026: the selected idea's case and its AI note's explain read are back.
"""
from __future__ import annotations

from fastapi.routing import iter_route_contexts   # T-823: included routers are a tree
from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.tests.test_runtime import make_settings

RETIRED = {
    # T-2144: the old NIFTY decision engine
    ("POST", "/api/ideas/replay/kite"), ("POST", "/api/ideas/replay/day"), ("POST", "/api/ideas/refresh"),
    ("GET", "/api/ideas/setup"), ("GET", "/api/ideas/explanation/{decision_id}"),
    ("GET", "/api/ideas/explanation/{decision_id}/ai"), ("GET", "/api/ideas/decision"),
    ("GET", "/api/ideas/market/nifty"), ("GET", "/api/ideas/breadth"), ("GET", "/api/ideas/providers"),
    ("GET", "/api/ideas/providers/insight/market/indices"), ("GET", "/api/ideas/history/latest"),
    # T-3266: the old Desk's own reads
    ("POST", "/api/ideas/desk/ai/ask"), ("GET", "/api/ideas/desk/ai/debrief"),
    ("GET", "/api/ideas/desk/watch"), ("GET", "/api/ideas/picks"), ("GET", "/api/ideas/observed-signals"),
    ("GET", "/api/ideas/session-outcomes"), ("GET", "/api/ideas/nifty-context"), ("GET", "/api/ideas/family-evidence"),
    ("GET", "/api/ideas/list/config"),
}
KEPT = {
    ("GET", "/api/ideas/history"), ("GET", "/api/ideas/market/regime"),
    ("GET", "/api/ideas/evidence/{decision_id}"), ("GET", "/api/ideas/evidence/{decision_id}/image"),
    ("GET", "/api/ideas/desk/view"),   # the Desk's one prepared read
    ("GET", "/api/ideas/desk/idea/{event_id}"),   # owner 9 Nov: the selected idea's case cards
    ("GET", "/api/ideas/desk/ai/explain"),   # owner 9 Nov: its AI note
}


def _app(tmp_path):
    return create_app(make_settings(tmp_path / "o.sqlite3", insight=False))


def test_retired_routes_are_gone_called_routes_and_kept_services_stay(tmp_path):
    app = _app(tmp_path)
    routes = {(m, r.path) for r in iter_route_contexts(app.routes) if r.path for m in (r.methods or ())}
    assert not RETIRED & routes
    assert KEPT <= routes
    assert app.state.picks_service is not None and app.state.observed_signals is not None


def test_signals_get_answers_from_the_signal_gateway_only(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        body = client.get("/api/ideas/signals").json()
    assert "counts" in body and body["family_status"] == "UNPROVEN"   # the gateway's shape
