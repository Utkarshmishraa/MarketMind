"""T-1931: GET /api/ideas/list carries the stored close_kind (T-1038) in each idea's approval projection, so
the Desk's 'ended today' row can say how a tracked trade ended. Old code: the projection had inbox_status, approved,
link_state and link_id only. SIMULATED ideas and links on a fixed clock; nothing reaches Kite."""
from __future__ import annotations

from ideas import clock as clk
from ideas.tests.test_monitor_links import approve, at, client, make_idea  # noqa: F401


def test_ideas_api_returns_the_close_kind_of_a_closed_link_and_none_otherwise(client):   # noqa: F811
    c, store, tracker = client
    with clk.use(clk.ManualClock(at("12:30"))):
        closed = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
        approve(store, make_idea("b", "Y26OCT100CE", 2), "10:05")
        store.transition_link(closed["link_id"], "CLOSED", only_from=("WAITING_ENTRY",), reason="SIMULATED close",
                              at=at("12:00").isoformat(), close_kind="PLAN_STOP")
        items = {i["idea_id"]: i for i in c.get("/api/ideas/list").json()["items"]}
    assert items["a"]["approval"]["link_state"] == "CLOSED"
    assert items["a"]["approval"]["close_kind"] == "PLAN_STOP"
    assert items["b"]["approval"]["link_state"] == "WAITING_ENTRY" and items["b"]["approval"]["close_kind"] is None
    # the rest of the projection is unchanged
    # T-2928: plus the Tracker leg the link holds (or held), so a closed trade keeps its idea
    assert set(items["a"]["approval"]) == {"inbox_status", "approved", "link_state", "link_id", "close_kind",
                                           "position_id"}
