"""Owner 26 Oct 2026 (in session): every option idea family is paper only (orchestrator/ideas/paper_only.py).

An option idea is still generated, stored and tracked, but raises no alert and cannot be approved (plain words, PAPER
ONLY label). Stock ideas and the user's own position alerts are unchanged. SIMULATED synthetic ideas only; nothing
reaches Kite or any network and nothing places orders.
"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from orchestrator import alert_budget
from orchestrator.alerts import facts
from orchestrator.alerts import service as alert_service
from orchestrator.api import create_app
from orchestrator.ideas import paper_only
from orchestrator.ideas.series import IST
from orchestrator.tests.test_backtest_gate import daily, gate_root, good_cell, idea, live_store  # noqa: F401
from orchestrator.tests.test_backtest_gate_enforce import set_mode
from orchestrator.tests.test_runtime import make_settings
from orchestrator.tests.test_t1357_negative_expectancy_hold import (alert_events, by_key, cells,  # noqa: F401
                                                                    negative_store, scenario)

NOW = datetime(2026, 10, 26, 10, 30, tzinfo=IST)


@pytest.fixture(autouse=True)
def switch_on(monkeypatch):
    monkeypatch.setenv(paper_only.ENV, "true")   # these tests check the switch ON (default OFF since 27 Oct)


def _row(event_type, category, status="PENDING_APPROVAL", **payload):
    return {"event_id": f"ev-{event_type}-{category}", "status": status, "category": category, "source": "IDEAS",
            "symbol": "KOTAKBANK", "title": f"{event_type} KOTAKBANK", "event_at": NOW.isoformat(),
            "payload": {"event_type": event_type, "idea_id": "b077fc2452848603", "price": 12.5, **payload}}


@pytest.mark.parametrize("family", ["STAGED_BREAKOUT", "STAGED_BREAKDOWN", "INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN",
                                    "BREAKOUT", "PULLBACK"])
@pytest.mark.parametrize("event_type", ["NEW_IDEA", "ACTIVATED", "STOP_HIT", "TARGET_1_HIT"])
def test_option_idea_raises_no_alert(family, event_type):
    acfg = alert_budget.load_config()
    assert facts.from_inbox(_row(event_type, "OPTION_IDEA", family=family), acfg, NOW) is None
    assert facts.from_inbox(_row(event_type, "IDEA", kind="OPTION", family=family), acfg, NOW) is None


def test_stock_idea_unchanged():
    fact = facts.from_inbox(_row("ACTIVATED", "STOCK_IDEA", kind="EQUITY"), alert_budget.load_config(), NOW)
    assert fact is not None and fact.entry is True and fact.severity == "action"
    assert not paper_only.applies(_row("ACTIVATED", "STOCK_IDEA", kind="EQUITY"))


def test_own_position_stop_alert_still_fires():
    row = _row("STOP_HIT", "PERSONAL_TRADE", status="ALERT_ONLY", kind="OPTION", position_id="22149a0739681983")
    row["source"] = "TRACKER"
    fact = facts.from_inbox(row, alert_budget.load_config(), NOW)
    assert fact is not None and fact.severity == "critical" and fact.subject == "pos:22149a0739681983"


def test_switch_off_restores_option_alerts(monkeypatch):
    monkeypatch.setenv(paper_only.ENV, "false")
    fact = facts.from_inbox(_row("ACTIVATED", "OPTION_IDEA"), alert_budget.load_config(), NOW)
    assert fact is not None and fact.severity == "action"


def test_option_idea_stored_tracked_and_approve_refused(tmp_path, cells, monkeypatch):   # noqa: F811
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "shadow")
    store = negative_store(tmp_path / "live.sqlite3")
    good = by_key(store.save_ideas(scenario()))["good1:NEW_IDEA"]
    # still stored (and pending: the idea engine tracks its paper outcome), but never an alert
    assert store.inbox.get(good["event_id"])["status"] == "PENDING_APPROVAL"
    assert facts.from_inbox(store.inbox.get(good["event_id"]), alert_service.inbox_tiers()) is None
    assert not [a for a in alert_events(tmp_path / "live.sqlite3", good["event_id"]) if a[0] != "NOT_ALERT"]
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        r = client.get(f"/api/orchestrator/inbox/{good['event_id']}", params={"fresh": "true"})
        assert r.status_code == 200, r.text
        item = r.json()["item"]
        assert item["approval"]["state"] == "REFUSED" and item["approval"]["never"][0] == paper_only.REASON
        assert item["paper_only"]["label"] == "PAPER ONLY"
        refused = client.post(f"/api/orchestrator/inbox/{good['event_id']}/approve",
                              json={"override_reason": "SIMULATED: trying to take a paper-only option idea"})
        assert refused.status_code >= 400 and paper_only.REASON in refused.text, refused.text
        assert store.inbox.get(good["event_id"])["status"] == "PENDING_APPROVAL"


def test_every_desk_list_read_labels_option_ideas_paper_only(tmp_path, cells, monkeypatch):   # noqa: F811
    """Live 26 Oct 14:15: the Desk's history and ideas reads carried no paper_only, so 67 option ideas sat in Take with
    care (only the approval read stamped it). Every list read the Desk uses now labels every option idea row."""
    from orchestrator.ideas import monitor
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 1, 10, 55, tzinfo=IST))
    set_mode(monkeypatch, "shadow")
    store = negative_store(tmp_path / "live.sqlite3")
    store.save_ideas(scenario())
    with TestClient(create_app(make_settings(tmp_path / "live.sqlite3", insight=False))) as client:
        for params in ({"mode": "live", "limit": 200, "view": "history"}, {"mode": "live", "limit": 200}):
            rows = [i for i in client.get("/api/orchestrator/inbox", params=params).json()["items"]
                    if i.get("category") == "OPTION_IDEA"]
            assert rows and all((i.get("paper_only") or {}).get("label") == "PAPER ONLY" for i in rows), params
        ideas = [i for i in client.get("/api/orchestrator/ideas", params={"mode": "live", "limit": 400}).json()["items"]
                 if i.get("kind") == "OPTION"]
        assert ideas and all((i.get("paper_only") or {}).get("label") == "PAPER ONLY" for i in ideas)
        queue = client.get("/api/orchestrator/monitor", params={"mode": "live", "view": "desk"}).json()["queue"]
        held = [i for rows in queue.values() if isinstance(rows, list) for i in rows if paper_only.is_option_idea(i)]
        assert held and all((i.get("paper_only") or {}).get("label") == "PAPER ONLY" for i in held)


def test_default_is_off_since_27_oct(monkeypatch):
    """Owner 27 Oct 09:35 IST: option alerts back on; with the env var unset an option idea alerts again."""
    monkeypatch.delenv(paper_only.ENV, raising=False)
    assert paper_only.enabled() is False
    fact = facts.from_inbox(_row("ACTIVATED", "OPTION_IDEA"), alert_budget.load_config(), NOW)
    assert fact is not None and fact.severity == "action"
