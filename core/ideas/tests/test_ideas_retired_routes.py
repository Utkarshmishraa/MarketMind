"""The ideas service's retired routes stay gone and its called routes stay (one file per behaviour; merged 17 Nov 2026
from the ticket files of T-2144, T-3266, T-1044, T-2138 and T-2784: every assertion of those files is kept here).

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
    assert "technical" not in body and body.get("instrument") != "NIFTY"   # never the old engine snapshot


def test_status_risk_today_reads_the_day_meter(tmp_path):
    app = _app(tmp_path)
    with TestClient(app) as client:
        meter = app.state.day_risk
        meter.sync_daily_state({"trade_date": meter._today(), "trades_taken": 2, "consecutive_losses": 0,
                                "daily_loss_premium_points": 5.0, "daily_loss_rupees": 650.0})
        block = client.get("/api/ideas/status").json()["risk_today"]
    assert block["available"] is True and block["trades_taken"] == 2 and block["daily_loss_rupees"] == 650.0


def test_the_equity_quote_route_is_gone():
    """T-1044: /api/ideas/equity-quote served only the retired equity quote monitor; the option monitor's stays."""
    from ideas.tracker_quotes import router
    paths = {route.path for route in router(None, None).routes}
    assert "/api/ideas/equity-quote" not in paths
    assert paths == {"/api/ideas/tracker-quote"}


def test_the_approve_path_and_its_written_reason_are_gone():
    """T-2138 (after T-2127) and owner 5 Nov 2026: the approve route, its Decision body, the written-reason override
    and the HELD_BACKTEST release are deleted; quote_rules.thin_only reads desk_action, never an approval state. The
    adopt-after-entry route keeps its own override_reason (LinkAdopt)."""
    import inspect
    from pathlib import Path

    from ideas.ideas import quote_rules
    from ideas.ideas.router import inbox_decisions, links
    from ideas.inbox import Inbox
    assert "also_from" not in inspect.signature(Inbox.decide).parameters
    assert not hasattr(inbox_decisions, "Decision")
    assert "override_reason" not in Path(inbox_decisions.__file__).read_text(encoding="utf-8")
    assert "override_reason" in links.LinkAdopt.model_fields   # adoption keeps its own reason (still used)
    source = "".join(p.read_text(encoding="utf-8") for p in Path(inbox_decisions.__file__).parent.glob("*.py"))
    assert "also_from" not in source and "released_from" not in source
    thin = inspect.getsource(quote_rules.thin_only)
    assert 'item.get("approval")' not in thin and '"OVERRIDE"' not in thin
    assert "desk_action.verdict" in thin
    web = Path(__file__).resolve().parents[2] / "web"
    assert not (web / "lib/desk-logic/desk-model.js").exists()   # T-3266: the old Desk's row model
    assert not (web / "components/desk/StepActions.jsx").exists() and not (web / "components/desk/useDeskActions.js").exists()


def test_the_equity_hand_off_and_the_approval_link_writer_are_gone(tmp_path):
    """T-2784: only the deleted approve route wrote equity_handoffs; the hand-off loop, its store reads and table, and
    monitor.create_link_on_approval are deleted. "I took this" / Skip and "Track with this plan" stay."""
    from ideas.ideas import monitor
    from ideas.ideas.store import IdeaStore
    assert not hasattr(IdeaStore, "pending_equity_handoffs") and not hasattr(IdeaStore, "accept_equity_handoff")
    assert not hasattr(monitor, "create_link_on_approval")
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='equity_handoffs'").fetchone() is None


def test_regime_classifier_lives_in_ideas():
    import importlib.util
    from ideas.ideas.regime import RegimeEvidence, classify_regime   # noqa: F401
    # T-2508 renamed the service folder to ideas: no `orchestrator` package at all, or (a leftover data folder making it a
    # namespace package on a machine) none with a regime module. find_spec of a dotted name raises when the parent is gone.
    assert importlib.util.find_spec("orchestrator") is None or importlib.util.find_spec("orchestrator.regime") is None
