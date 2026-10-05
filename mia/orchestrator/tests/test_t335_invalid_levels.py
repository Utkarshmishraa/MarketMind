"""T-335: incoherent levels are never approvable and never counted; a trailed stop is not an error."""
from datetime import datetime

import pytest

from orchestrator.ideas.level_check import annotate_levels, levels_issue
from orchestrator.ideas.series import IST
from orchestrator import session_outcomes as so


@pytest.mark.parametrize("side,entry,stop,targets,issue", [
    ("BUY", 14.1, 14.1, [15.5], "STOP_NOT_BELOW_ENTRY"),          # VBL as stored (trailed to cost)
    ("BUY", 5.6, 6.3, [6.3], "STOP_NOT_BELOW_ENTRY"),             # ITC
    ("BUY", 0.0, 0.0, [], "ENTRY_MISSING_OR_NOT_POSITIVE"),       # WATCH_ONLY rows
    ("BUY", 14.1, 0.0, [15.5], "STOP_MISSING_OR_NOT_POSITIVE"),
    ("BUY", 14.1, 12.0, [13.0], "TARGET_ON_WRONG_SIDE_OF_ENTRY"),
    ("SELL", 100.0, 100.0, [95.0], "STOP_NOT_ABOVE_ENTRY"),
    ("SELL", 100.0, 98.0, [95.0], "STOP_NOT_ABOVE_ENTRY"),
    ("SELL", 100.0, 104.0, [105.0], "TARGET_ON_WRONG_SIDE_OF_ENTRY"),
    ("BUY", 14.1, 12.0, [15.5], None), ("SELL", 100.0, 104.0, [95.0], None)])
def test_levels_issue(side, entry, stop, targets, issue):
    assert levels_issue(side, entry, stop, targets) == issue


def _idea(**kw):
    base = {"idea_id": "i1", "kind": "OPTION", "side": "BUY", "status": "ACTIVE", "entry": 14.1, "stop": 14.1,
            "targets": [15.5, 17.0, 18.5], "exit_state": {"initial_stop": 12.0},
            "events": [{"type": "IDEA", "price": 14.1, "at": "2026-10-05T14:00:00+05:30",
                        "detail": {"stop": 12.0, "targets": [15.5, 17.0, 18.5]}}]}
    base.update(kw)
    return base


def test_trailed_stop_at_cost_is_valid_and_flagged_trailed():
    row = annotate_levels(_idea())   # the 6 Oct "VBL 14.1 / 14.1": initial stop 12.0, moved to cost after target 1
    assert row["levels_valid"] is True and row["levels_issue"] is None
    assert row["initial_stop"] == 12.0 and row["stop_trailed"] is True


def test_entered_idea_whose_initial_stop_is_not_below_entry_is_invalid():
    row = annotate_levels(_idea(exit_state={}, events=[{"type": "ACTIVATED", "price": 14.1, "at": "x",
                                                        "detail": {"stop": 14.1, "targets": [15.5]}}]))
    assert row["levels_valid"] is False and row["levels_issue"] == "STOP_NOT_BELOW_ENTRY"


def test_unpriced_watch_only_is_marked_not_priced():
    row = annotate_levels(_idea(status="WATCH_ONLY", entry=0.0, stop=0.0, targets=[], exit_state={},
                                events=[{"type": "WATCHLIST", "price": 0.0, "at": "x", "detail": {}}]))
    assert row["levels_valid"] is False and row["levels_issue"] == "LEVELS_NOT_PRICED"


def test_equity_sell_and_buy():
    sell = {"side": "SELL", "kind": "EQUITY", "entry": 3225.7, "stop": 3389.2, "targets": [3143.95],
            "events": [{"type": "NEW_IDEA", "price": 3225.7, "at": "x", "detail": {"stop": 3389.2, "targets": [3143.95]}}]}
    assert annotate_levels(sell)["levels_valid"] is True
    sell["events"][0]["detail"]["stop"] = 3100.0
    assert annotate_levels(sell)["levels_issue"] == "STOP_NOT_ABOVE_ENTRY"
    buy = {"side": "BUY", "kind": "EQUITY", "entry": 100.0, "stop": 100.0, "targets": [105.0],
           "events": [{"type": "NEW_IDEA", "price": 100.0, "at": "x", "detail": {"stop": 100.0, "targets": [105.0]}}]}
    assert annotate_levels(buy)["levels_issue"] == "STOP_NOT_BELOW_ENTRY"


def test_session_outcomes_drop_r_and_rupees_for_invalid_levels():
    idea = {"idea_id": "i2", "kind": "OPTION", "side": "BUY", "family": "STAGED_BREAKOUT", "status": "CLOSED",
            "symbol": "VBL", "entry": 14.1, "stop": 14.1, "targets": [15.5], "entry_at": "2026-10-05T14:31:00+05:30",
            "contract": {"lot_size": 1275, "tradingsymbol": "VBL26OCT435CE"}, "exit_state": {},
            "events": [{"type": "ACTIVATED", "price": 14.1, "at": "2026-10-05T14:31:00+05:30",
                        "detail": {"stop": 14.1, "targets": [15.5]}},
                       {"type": "TARGET_1_HIT", "price": 15.5, "at": "2026-10-05T14:40:00+05:30", "detail": {}}]}
    row = so.build_row(idea, None, "LIVE", None)
    assert row["levels_valid"] is False and row["levels_issue"] == "STOP_NOT_BELOW_ENTRY"
    assert row["r_multiple"] is None and row["net_rupees_1_lot"] is None
    summary = so.summarise([row])
    assert summary["levels_invalid"] == 1 and summary["net_rupees_1_lot"] is None


def test_store_keeps_incoherent_entry_as_evidence_but_never_routes_it(tmp_path):
    from orchestrator.ideas.store import IdeaStore
    from orchestrator.tests.test_idea_lifecycle_t252 import ACTIVATED, IDEA, LEVELS, make
    s = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    s.initialize()
    bad = dict(LEVELS, stop=5.1)   # stop == entry (5.1)
    created = s.save_ideas([make("BAD", [("IDEA", "10:06", 5.1, dict(bad)), ("ACTIVATED", "10:20", 5.1, dict(bad))],
                                 "ACTIVE")])
    assert created == []
    assert [e["type"] for e in s.idea("BAD")["events"]] == ["IDEA", "ACTIVATED"]
    good = s.save_ideas([make("GOOD", [IDEA, ACTIVATED], "ACTIVE")])
    assert len(good) == 2


def test_approval_card_with_invalid_levels_is_blocked(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.ideas import monitor
    from orchestrator.ideas.store import IdeaStore
    from orchestrator.tests.test_runtime import make_settings
    monkeypatch.setattr(monitor, "clock", lambda: datetime(2026, 10, 6, 10, 30, tzinfo=IST))
    path = tmp_path / "live.sqlite3"
    store = IdeaStore(path, "LIVE")
    store.initialize()
    ids = {}
    for name, stop in (("bad", 14.1), ("ok", 12.0)):
        ids[name] = f"ev-{name}"
        store.inbox.accept(event_id=ids[name], source="IDEAS", category="OPTION_IDEA", title=name, message=name,
                           symbol="VBL", event_at="2026-10-06T10:20:00+05:30",
                           payload={"idea_id": name, "event_type": "ACTIVATED", "price": 14.1, "kind": "OPTION",
                                    "symbol": "VBL", "side": "BUY", "contract": None, "mode": "ALERT",
                                    "detail": {"stop": stop, "targets": [15.5]}})
    with TestClient(create_app(make_settings(path, insight=False))) as client:
        items = {i["event_id"]: i for i in client.get("/api/orchestrator/inbox").json()["items"]}
        assert "INVALID_LEVELS" in items[ids["bad"]]["blocked_by"] and "blocked_by" not in items[ids["ok"]]
        refused = client.post(f"/api/orchestrator/inbox/{ids['bad']}/approve", json={"override_reason": "x" * 30})
        assert refused.status_code == 409 and "INVALID_LEVELS" in refused.json()["detail"]
        other = client.post(f"/api/orchestrator/inbox/{ids['ok']}/approve")   # may fail for other reasons, never this one
        assert "INVALID_LEVELS" not in str(other.json())


def test_early_exit_study_uses_the_stop_in_force_at_entry():
    from types import SimpleNamespace as NS
    from replay_lab.tools.early_exit_study import initial_stop
    event = NS(type="ACTIVATED", detail={"stop": 12.0})
    idea = NS(events=[event], exit_state={}, stop=14.1)   # simulated idea whose final stop was trailed to cost
    assert initial_stop(idea) == 12.0
    assert initial_stop(NS(events=[], exit_state={"initial_stop": 11.0}, stop=14.1)) == 11.0


def test_second_lifecycle_pairs_the_last_entry_with_its_own_initial_stop():
    row = _idea(entry=13.3, stop=15.0, targets=[15.0, 16.5, 18.0], exit_state={"initial_stop": 11.0},
                events=[{"type": "IDEA", "price": 10.6, "at": "a", "detail": {"stop": 8.45, "targets": [12.0]}},
                        {"type": "ACTIVATED", "price": 10.6, "at": "b", "detail": {"stop": 8.45, "targets": [12.0]}},
                        {"type": "IDEA", "price": 13.3, "at": "c", "detail": {"stop": 11.0, "targets": [15.0]}},
                        {"type": "ACTIVATED", "price": 13.3, "at": "d", "detail": {"stop": 11.0, "targets": [15.0]}}])
    assert annotate_levels(row)["levels_valid"] is True   # the 6 Oct UPL row
