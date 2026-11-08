"""T-2509 F2 (owner 31 Oct 2026: "ADD a warning-only personal daily-loss limit"): GET /api/ideas/risk-day serves
``room_today`` {limit, used, left, losses_in_a_row, warn_at, state OK|NEAR|OVER|NO_LIMIT|UNKNOWN, source} and the
owner's limit is set like the alerts-per-day cap (ui_prefs). It only WARNS: no gate, alert, approval or size reads it.

Old code: risk-day had no room_today, no limit could be saved (no /ui-prefs/day-loss), and the one day-loss preference
was a realised-only guardrail row. SIMULATED legs, a temporary database, no Tracker, no Kite, no orders."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from ideas import room_today as rt
from ideas.storage import Repository

MIA = Path(__file__).resolve().parents[2]
PATTERN = {"facts": {"losses_in_a_row": 2}}


def test_no_limit_is_no_limit_and_the_loss_stays_a_fact():
    out = rt.room({"value": None}, {"used": 4000.0}, PATTERN)
    assert out["state"] == "NO_LIMIT" and out["limit"] is None and out["left"] is None and out["used"] == 4000.0
    assert out["losses_in_a_row"] == 2 and out["blocking"] is False and out["enforcement"] == "ADVISORY"
    assert "owner setting 31 Oct 2026" in out["source"]


@pytest.mark.parametrize("used, state, left", [(0.0, "OK", 10000.0), (7499.0, "OK", 2501.0), (7500.0, "NEAR", 2500.0),
                                               (9999.0, "NEAR", 1.0), (10000.0, "OVER", 0.0), (12500.0, "OVER", -2500.0)])
def test_near_within_a_quarter_of_the_limit_and_over_at_it(used, state, left):
    out = rt.room({"value": 10000.0, "set_at": "2026-10-31T10:00:00+00:00"}, {"used": used}, PATTERN)
    assert out["state"] == state and out["left"] == left and out["warn_at"] == 7500.0 and out["limit"] == 10000.0


def test_an_unreadable_day_is_unknown_never_room_left():
    out = rt.room({"value": 10000.0}, {"used": None, "unavailable": {"used": "charges unknown on X"}}, None)
    assert out["state"] == "UNKNOWN" and out["left"] is None and out["reason"] == "charges unknown on X"
    assert out["losses_in_a_row"] is None


@pytest.fixture
def repo(tmp_path):
    from ideas.ideas.persistence_migrations import ensure_persistence_schema
    r = Repository(tmp_path / "o.sqlite3")
    ensure_persistence_schema(r.database_path)
    return r


def test_the_owner_sets_and_clears_the_limit_like_the_alert_cap(repo):
    assert rt.read_limit(repo)["value"] is None                         # guardrails.yaml default: no limit
    saved = rt.set_limit(repo, "6000", source="System")
    assert saved["value"] == 6000.0 and saved["source"] == "System" and saved["set_at"]
    assert rt.read_limit(repo)["value"] == 6000.0                       # every device reads the same value
    assert rt.set_limit(repo, None)["value"] is None


@pytest.mark.parametrize("bad", ["abc", -1, float("nan"), float("inf"), 2e8, True and "x"])
def test_bad_limits_are_refused(repo, bad):
    with pytest.raises(ValueError):
        rt.set_limit(repo, bad)
    assert rt.read_limit(repo)["value"] is None


def _client(monkeypatch, legs, limit_value):
    from fastapi.testclient import TestClient
    from ideas import risk_budget_router as rbr
    from ideas.tests.test_risk_budget import _router_client

    async def fake_legs(url):
        return legs, None
    client: TestClient = _router_client(monkeypatch, {"opening_balance": 100000.0, "live_balance": 90000.0,
                                                      "collateral": 0.0, "fetched_at": "2026-10-31T09:05:00+05:30"})
    monkeypatch.setattr(rbr, "fetch_legs", fake_legs)
    monkeypatch.setattr(rt, "read_limit", lambda repo: {"value": limit_value, "set_at": None, "source": "System"})
    return client


def test_risk_day_serves_room_today_from_the_day_loss(monkeypatch):
    from ideas import capital_snapshot
    legs = [{"status": "CLOSED", "name": "NIFTY PE", "realised_gross": -8000.0, "charges": 40.0, "side": "BUY",
             "kind": "OPTION"}]
    try:
        body = _client(monkeypatch, legs, 10000.0).get("/api/ideas/risk-day").json()
    finally:
        capital_snapshot.reset_memory()
    room = body["room_today"]                                            # old code: KeyError
    assert room["used"] == 8040.0 and room["left"] == 1960.0 and room["state"] == "NEAR" and room["warn_at"] == 7500.0
    assert room["blocking"] is False


def test_the_day_loss_routes_read_and_validate(monkeypatch, repo):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ideas import capital_snapshot, risk_budget_router as rbr
    app = FastAPI()
    app.include_router(rbr.build_router(repository=repo))
    c = TestClient(app)
    try:
        assert c.get("/api/ideas/ui-prefs/day-loss").json()["value"] is None   # old code: 404
        assert c.post("/api/ideas/ui-prefs/day-loss", json={"value": 5000}).json()["value"] == 5000.0
        assert c.post("/api/ideas/ui-prefs/day-loss", json={"value": "lots"}).status_code == 422
        assert c.get("/api/ideas/ui-prefs/day-loss").json()["value"] == 5000.0
    finally:
        capital_snapshot.bind(None)
        capital_snapshot.reset_memory()


def test_the_limit_only_warns_no_gate_alert_approval_or_size_reads_it():
    """D-006: the only readers of room_today / the limit are the risk-day route (display), this module and (T-3274) the
    System Settings view, which reads the limit's own GET route back for display beside its input (as the page did)."""
    readers = []
    for path in sorted((MIA).rglob("*.py")):
        rel = path.relative_to(MIA).as_posix()
        if "/tests/" in f"/{rel}" or rel.startswith(("web/", "tests/")):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if re.search(r"\broom_today\.(?!py\b)\w|import [^\n]*\broom_today\b|[\"']room_today[\"']|ui-prefs/day-loss|"
                     r"[\"']day_loss_rupees[\"']", text):
            readers.append(rel)
    assert sorted(readers) == ["ideas/risk_budget_router.py", "ideas/room_today.py", "ideas/system_view/parts.py"], readers
    parts = (MIA / "ideas/system_view/parts.py").read_text(encoding="utf-8")
    assert not re.search(r"\b(?:gate|approve|suppress|block)\w*\(", parts)   # a display read: nothing decides on it
    source = (MIA / "ideas/room_today.py").read_text(encoding="utf-8")
    assert not re.search(r"\b(?:gate|approve|suppress|block)\w*\(", source)
