"""T-254 (WS-E, FT-09 / FT-19 / O-3 / O-4): the /monitor read model for the trading desk. Newest entry on top, the queue
holds ENTRY ideas only, lifecycle notices go to the alerts feed, index plans become a watch list without approval, closed
positions come with a list. Static checks of the page code (one chart factory, no persisted Replay) are at the bottom.
Everything is SIMULATED: no Kite, no orders."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from orchestrator.ideas import monitor
from orchestrator.tests.test_monitor_links import (CFG, DAY, at, build, contract, env, make_idea,  # noqa: F401
                                                    position)

DASHBOARD = Path(__file__).resolve().parents[1] / "dashboard"


def inbox_row(store, event_id, hm, event_type, category="OPTION_IDEA", payload=None):
    when = at(hm).isoformat()
    store.inbox.accept(event_id=event_id, source="IDEAS", category=category, title=f"{event_type} · X",
                       message="SIMULATED", symbol="X", event_at=when,
                       payload={"idea_id": f"idea-{event_id}", "event_type": event_type, "kind": "OPTION",
                                "contract": contract("X26OCT100CE", 1), **(payload or {})})


@pytest.mark.parametrize("category,event_type,expected", [
    ("OPTION_IDEA", "IDEA", "entry"), ("OPTION_IDEA", "ACTIVATED", "entry"), ("STOCK_IDEA", "NEW_IDEA", "entry"),
    ("OPTION_IDEA", "TARGET_1_HIT", "lifecycle"), ("OPTION_IDEA", "STOP_HIT", "lifecycle"),
    ("OPTION_IDEA", "IDEA_EXPIRED", "lifecycle"), ("OPTION_IDEA", "TRAILING_STOP_HIT", "lifecycle"),
    ("WATCHLIST", "WATCHLIST", "watch"), ("INDEX_PLAN", "INDEX_PLAN", "watch"),
    # a new family (e.g. INTRADAY_44EMA_PULLBACK) is an entry idea: the rule never lists families
    ("OPTION_IDEA", "IDEA", "entry")])
def test_queue_kind(category, event_type, expected):
    assert monitor.queue_kind({"category": category, "payload": {"event_type": event_type}}, CFG) == expected


def test_queue_is_entry_ideas_newest_first_and_the_rest_is_split_out(env):
    store, tracker = env
    inbox_row(store, "old", "10:00", "IDEA")
    inbox_row(store, "newer", "11:00", "IDEA")
    inbox_row(store, "stop", "11:30", "STOP_HIT")
    inbox_row(store, "target", "11:31", "TARGET_1_HIT")
    inbox_row(store, "plan", "09:30", "INDEX_PLAN", "INDEX_PLAN", {"bullish_above": 100.0, "bearish_below": 90.0})
    body = build(store, "11:40")
    assert [i["event_id"] for i in body["queue"]["items"]] == ["newer", "old"]            # newest first
    assert [i["event_id"] for i in body["queue"]["watch"]] == ["plan"]                    # watch card, not approvable
    assert body["queue"]["counts"]["pending_by_segment"]["FNO"] == 2                      # entry ideas only
    alert_ids = {a["event_id"] for a in body["alerts"]}
    assert {"stop", "target"} <= alert_ids and "old" not in alert_ids                      # lifecycle -> alerts feed
    assert all(a["name"] == "X26OCT100CE" for a in body["alerts"] if a["event_id"] in {"stop", "target"})


def test_active_positions_newest_entry_first_carried_last_and_closed_list(env):
    store, tracker = env
    tracker.items = [position("a", "A26OCT100CE", "09:20"), position("b", "B26OCT100CE", "11:00"),
                     position("c", "C26OCT100CE", None, first_seen="09:15"),
                     position("d", "D26OCT100CE", "10:00", status="CLOSED")]
    body = build(store, "12:30")
    assert [r["position_id"] for r in body["active"]] == ["b", "a", "c"]
    assert all("instrument_token" in r for r in body["active"])
    closed = body["closed_today"]
    assert closed["count"] == 1 and closed["items"][0]["key"] == "d" and closed["items"][0]["name"]
    tracker.items = list(reversed(tracker.items))
    assert [r["position_id"] for r in build(store, "12:31")["active"]] == ["b", "a", "c"]   # never by P&L or Tracker order


def test_waiting_idea_summary_carries_the_chart_token(env):
    store, tracker = env
    from orchestrator.tests.test_monitor_links import approve
    approve(store, make_idea("a", "X26OCT100CE", 77), "10:05")
    waiting = build(store, "10:10")["waiting"]
    assert waiting[0]["idea"]["instrument_token"] == 77


# ── static checks of the page code ──────────────────────────────────────────────────────────────────────────────────

def read(name: str) -> str:
    return (DASHBOARD / name).read_text(encoding="utf-8")


def test_every_chart_goes_through_the_one_factory_and_the_wheel_never_zooms():
    callers = {}
    for path in DASHBOARD.glob("*"):
        if path.suffix in {".js", ".html"} and path.name != "chart-library.js":
            hits = len(re.findall(r"LightweightCharts\.createChart\(", path.read_text(encoding="utf-8")))
            if hits:
                callers[path.name] = hits
    assert callers == {"index.html": 1}, callers                       # only the factory touches the library
    for name in ("ideas-view.js", "option-alerts.js", "related-charts.js", "replay-view.js"):
        assert "MIA_CHART.create(" in read(name), name
    html = read("index.html")
    factory = html[html.index("window.MIA_CHART"):]
    assert "SCROLL = {mouseWheel: false" in factory and "SCALE = {mouseWheel: false" in factory
    assert "...SCROLL" in factory and "...SCALE" in factory            # forced after the caller's own options
    assert "event.ctrlKey || event.metaKey" in factory and "Escape" in factory and "mouseleave" in factory


def test_page_always_opens_live_and_orders_newest_first():
    js = read("ideas-view.js")
    assert "Item('ideas-mode'" not in js                                      # FT-05: Replay is never remembered
    assert "let mode = 'live';" in js
    assert "oldest first" not in js and "newestFirst" in js and "orderActive" in js
    assert "rerun replay" not in js                                    # developer text never shown to the trader (O-4)
    assert "hovering(" in js and "GHOST_MS" in js                      # hover-freeze and grey-in-place
    # the watch card has no approve / reject controls
    watch = js[js.index("function renderWatch"):js.index("// ── polling")]
    assert "Approve" not in watch and "Track this trade" not in watch and "Reject" not in watch   # owner 18 Oct wording


def test_replay_tab_loads_from_kite_only_on_first_visit():
    js = read("replay-view.js")
    assert "workspace-visible" in js[js.index("let started"):] and "\n  initial();\n})();" not in js
