"""T-2128: GET /monitor?view=dashboard, the Dashboard's own monitor read (read_views.dashboard_view).

Old code: the Dashboard read the default /monitor body (600-714 KB live on 29 Oct, budget 450,000 B) although it reads
only the day summary, the open positions' underlyings and the first queue ideas' name / entry / quote; view=dashboard
was refused (422). These tests pin the fields the Dashboard reads (mia/web/components/dashboard model.js yourDayView /
toApprove / premiumFacts / itemName, template.js mySymbols) and that no other view or lane changes. Rows are SIMULATED;
no Kite, no network, no orders."""
from __future__ import annotations

import copy

from orchestrator.ideas import read_views
from orchestrator.tests.test_t566_inbox_diet import MONITOR, PENDING_ROWS, client, seed  # noqa: F401 (fixture)

QUEUE_LANES = ("items", "blocked", "hard_to_exit", "held", "notices", "watch")


def _lanes(body: dict) -> dict:
    queue = body.get("queue") or {}
    return {lane: [r.get("event_id") for r in queue.get(lane) or []] for lane in QUEUE_LANES}


def test_dashboard_view_is_small_and_carries_every_field_the_dashboard_reads(client):  # noqa: F811
    c, store = client
    seed(store, lapsed=0)
    full_r, dash_r = c.get(MONITOR), c.get(MONITOR, params={"view": "dashboard"})
    assert dash_r.status_code == 200, dash_r.text           # old code: 422 (view not allowed)
    full, dash = full_r.json(), dash_r.json()
    assert len(dash_r.content) < 450_000 and len(dash_r.content) < len(full_r.content) / 4, len(dash_r.content)
    assert dash["view"] == "dashboard" and dash_r.headers["etag"].startswith('"dashboard-')
    # top level: as_of, counts.queue, active_reason, closed_today (day + items) whole
    assert dash["as_of"] == full["as_of"] and dash["counts"] == full["counts"]
    assert dash.get("active_reason") == full.get("active_reason") and dash["closed_today"] == full["closed_today"]
    # mySymbols: every open position's underlying / symbol / tradingsymbol
    assert [(r.get("underlying"), r.get("symbol"), r.get("tradingsymbol")) for r in dash["active"]] == \
        [(r.get("underlying"), r.get("symbol"), r.get("tradingsymbol")) for r in full["active"]]
    # toApprove / premiumFacts / itemName / mySymbols: every queue.items row, same order
    items, rows = full["queue"]["items"], dash["queue"]["items"]
    assert len(rows) == len(items) and len(items) + len(full["queue"]["blocked"]) == PENDING_ROWS
    for f, d in zip(items, rows):
        assert (d["event_id"], d.get("symbol"), d.get("title"), d.get("segment")) == \
            (f["event_id"], f.get("symbol"), f.get("title"), f.get("segment"))
        assert d["payload"]["price"] == f["payload"]["price"]
        for k in ("display_name", "tradingsymbol", "underlying"):
            assert d["payload"]["contract"].get(k) == f["payload"]["contract"].get(k)
        for k in ("ask", "ltp", "bid", "as_of"):
            assert d["liquidity"].get(k) == f["liquidity"].get(k)
        chase = [ch for ch in f["risk_gate"]["checks"] if ch["name"] == "premium_chase"]
        assert d["risk_gate"]["checks"] == [{k: ch[k] for k in ("name", "status", "limit") if k in ch} for ch in chase]
    assert "shared" not in dash and set(dash["queue"]) == {"items"}


def test_dashboard_view_changes_no_lane_and_no_other_view(client):  # noqa: F811
    """T-1972 lesson: every lane's rows are identical before and after; rendering the dashboard view edits nothing."""
    c, store = client
    seed(store, lapsed=5, pending=8)
    full = c.get(MONITOR).json()
    full.pop("snapshot", None)
    result = copy.deepcopy(full)
    before = {view: read_views.shape_monitor(copy.deepcopy(result), view) for view in (None, "desk", "alerts")}
    read_views.shape_monitor(result, "dashboard")
    assert result == full                                                        # the build is not changed
    after = {view: read_views.shape_monitor(copy.deepcopy(result), view) for view in (None, "desk", "alerts")}
    assert after == before
    assert {v: _lanes(b) for v, b in after.items()} == {v: _lanes(b) for v, b in before.items()}
    assert _lanes(read_views.shape_monitor(result, None)) == _lanes(full)
    assert c.get(MONITOR, params={"view": "nope"}).status_code == 422


def test_unreadable_tracker_stays_null_and_missing_blocks_stay_missing():
    view = read_views.dashboard_view({"as_of": "t", "active": None, "queue": {"items": [{"event_id": "e1"}]}})
    assert view["active"] is None and view["queue"]["items"] == [{"event_id": "e1"}] and "closed_today" not in view
