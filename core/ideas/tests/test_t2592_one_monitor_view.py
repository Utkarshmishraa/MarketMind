"""T-2592 (target architecture view 03): one /monitor read per browser tab.

Old code: a Desk tab polled view=alerts (the shell's rail) and view=desk every 15 s, a Dashboard tab view=alerts and
view=dashboard. Now the Dashboard reads the shell's view=alerts answer (view=dashboard is deleted) and a Desk tab reads
only view=desk, which the rail evaluates too. These tests pin that view=alerts carries every field the Dashboard reads
(core/web/components/dashboard/model.js deskWaiting, lib/story-match.ts monitorSymbols), that view=desk carries every
field of view=alerts, and that view=dashboard is refused. Rows are SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import copy

from ideas.ideas import read_views
from ideas.tests.test_t566_inbox_diet import MONITOR, client, seed  # noqa: F401 (fixture)


def _covers(full, part, where="body"):
    """Every key (nested) of `part` is in `full` with the same value; lists are compared row by row."""
    if isinstance(part, dict):
        assert isinstance(full, dict), where
        for k, v in part.items():
            if k == "view":
                continue
            assert k in full, f"{where}.{k}"
            _covers(full[k], v, f"{where}.{k}")
    elif isinstance(part, list):
        assert isinstance(full, list) and len(full) == len(part), where
        for i, (f, p) in enumerate(zip(full, part)):
            _covers(f, p, f"{where}[{i}]")
    else:
        assert full == part, where


def test_alerts_view_carries_every_field_the_dashboard_reads(client):  # noqa: F811
    c, store = client
    seed(store, lapsed=0)
    full, alerts = c.get(MONITOR).json(), c.get(MONITOR, params={"view": "alerts"}).json()
    assert alerts["view"] == "alerts" and alerts["as_of"] == full["as_of"]
    assert alerts["counts"] == {"queue": full["counts"]["queue"]}                  # old code: no counts (KeyError)
    assert [(r.get("underlying"), r.get("symbol"), r.get("tradingsymbol")) for r in alerts["active"]] == \
        [(r.get("underlying"), r.get("symbol"), r.get("tradingsymbol")) for r in full["active"]]
    items, rows = full["queue"]["items"], alerts["queue"]["items"]
    assert [r["event_id"] for r in rows] == [r["event_id"] for r in items]
    for f, a in zip(items, rows):
        assert a.get("symbol") == f.get("symbol")
        for k in ("tradingsymbol", "underlying"):
            assert a["payload"]["contract"].get(k) == f["payload"]["contract"].get(k)


def test_counts_are_left_out_when_the_build_has_none():
    view = read_views.alerts_view({"as_of": "t", "active": [{"key": "p1", "underlying": "NIFTY", "pnl": 1}]})
    assert "counts" not in view and view["active"] == [{"key": "p1", "underlying": "NIFTY", "link": None}]


def test_desk_view_carries_every_field_of_the_alerts_view(client):  # noqa: F811
    """The rail on a Desk tab evaluates the Desk's own answer: nothing it reads may be missing there."""
    c, store = client
    seed(store, lapsed=3, pending=6)
    desk, alerts = c.get(MONITOR, params={"view": "desk"}).json(), c.get(MONITOR, params={"view": "alerts"}).json()
    for key in ("snapshot",):
        desk.pop(key, None), alerts.pop(key, None)
    _covers(desk, {k: v for k, v in alerts.items() if k not in ("queue", "counts", "active")})
    assert desk["counts"]["queue"] == alerts["counts"]["queue"]
    by_id = {r["event_id"]: r for r in desk["queue"]["items"]}
    for row in alerts["queue"]["items"]:
        _covers(by_id[row["event_id"]], row, f"queue.items[{row['event_id']}]")
    _covers([{k: r.get(k) for k in ("position_id", "key", "underlying", "symbol", "tradingsymbol")} for r in desk["active"]],
            [{k: r.get(k) for k in ("position_id", "key", "underlying", "symbol", "tradingsymbol")} for r in alerts["active"]])


def test_dashboard_view_is_gone_and_no_view_changes_the_build(client):  # noqa: F811
    c, store = client
    seed(store, lapsed=5, pending=8)
    assert c.get(MONITOR, params={"view": "dashboard"}).status_code == 422          # old code: 200
    full = c.get(MONITOR).json()
    full.pop("snapshot", None)
    result = copy.deepcopy(full)
    for view in (None, "desk", "alerts"):
        read_views.shape_monitor(result, view)
    assert result == full
