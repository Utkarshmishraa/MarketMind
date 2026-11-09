"""T-3266 round 2 (owner 8 Nov 2026: dead code goes now with its tests): the server reads only the old Desk made are
deleted, not left running for nobody: the Desk AI explain / ask / debrief, the Desk watch, the picks board, the observed
board, the session outcomes, the NIFTY card, the family evidence and the ideas config read. Their kept services stay
(the picks for the game plan, the observed outcomes worker for the strategy register, the NIFTY context source, the
family evidence read model for the Ask card and the register, the session outcomes read model for the day review).
Old code: every route below answered. Owner 9 Nov 2026 (restore every lost feature): the AI note's explain read is
back for the selected idea's case (ideas/desk_ai_explain.py), with the idea case read; ask and debrief stay gone."""
from __future__ import annotations

from ideas.tests.test_runtime import make_settings

RETIRED = {
    ("POST", "/api/ideas/desk/ai/ask"), ("GET", "/api/ideas/desk/ai/debrief"),
    ("GET", "/api/ideas/desk/watch"), ("GET", "/api/ideas/picks"), ("GET", "/api/ideas/observed-signals"),
    ("GET", "/api/ideas/session-outcomes"), ("GET", "/api/ideas/nifty-context"), ("GET", "/api/ideas/family-evidence"),
    ("GET", "/api/ideas/list/config"),
}


def test_the_old_desk_reads_are_gone_and_their_kept_services_still_run(tmp_path):
    from fastapi.routing import iter_route_contexts
    from ideas.api import create_app
    app = create_app(make_settings(tmp_path / "o.sqlite3", insight=False))
    routes = {(m, r.path) for r in iter_route_contexts(app.routes) if r.path for m in (r.methods or ())}
    assert not RETIRED & routes
    assert ("GET", "/api/ideas/desk/view") in routes   # the Desk's one prepared read
    assert ("GET", "/api/ideas/desk/idea/{event_id}") in routes   # owner 9 Nov: the selected idea's case cards
    assert ("GET", "/api/ideas/desk/ai/explain") in routes   # owner 9 Nov: its AI note
    assert app.state.picks_service is not None and app.state.observed_signals is not None
