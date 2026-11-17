"""T-1380: the one-writer /monitor snapshot (ideas/ideas/desk_snapshot.py).

Root cause (owner 22 Oct 2026): every open screen made the Orchestrator rebuild /monitor (stores, card annotation, quote
wait: ~3 s a build), every ~10 s per screen; an unchanged state was rebuilt whenever a read came after the 5 s window.
Now one component builds the view once per change per (mode, segment), keeps it with its version and serves every GET
from it; a change hint while a screen is open rebuilds once and announces ``monitor_changed`` on the event stream.
Pinned here: N screens polling an unchanged state make ONE build; a change hint or a router write makes the next read
current; quote ages are computed at serve time (a FRESH quote that ages past the limit is served STALE); the snapshot
says when it was built; a push build announces itself once and our own announcement never triggers another build.
Every row and position is SIMULATED; no Kite, no orders."""
from __future__ import annotations

import asyncio
import json

from ideas.ideas import desk_snapshot, monitor, monitor_build
from ideas.ideas.router import monitor_view
from ideas.ideas.router import shared as router_shared
from ideas.tests.test_monitor_links import Tracker, position
from ideas.tests.test_t566_inbox_diet import seed
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401 - fixture

MONITOR = "/api/ideas/monitor"


def every_read_rebuilds(monkeypatch) -> None:
    """Tests whose state changes without a change hint (a stubbed Tracker, a patched quote) read past every window;
    no background push / price build runs beside their counted reads (no screen holds a lease). T-3280: an aged idle
    build is not served kept either, so each read is answered by its own build."""
    monkeypatch.setattr(desk_snapshot.MonitorSnapshot, "aged_kept", lambda self, key: None)
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    monkeypatch.setattr(monitor_view, "MONITOR_IDLE_REVALIDATE_SECONDS", 0.0)
    monkeypatch.setattr(monitor_view, "MONITOR_PRICE_REFRESH_SECONDS", 0.0)
    monkeypatch.setattr(desk_snapshot, "VIEWER_LEASE_SECONDS", 0.0)


class FakeClock:
    def __init__(self) -> None:
        import time
        self.real, self.offset = time.monotonic, 0.0

    def __call__(self) -> float:
        return self.real() + self.offset


def _count_builds(monkeypatch) -> list[int]:
    calls: list[int] = []
    real = monitor_build.build_monitor

    async def counted(*args, **kwargs):
        calls.append(1)
        return await real(*args, **kwargs)
    monkeypatch.setattr(monitor_build, "build_monitor", counted)
    return calls


def test_snapshot_many_screens_polling_an_unchanged_state_make_one_build(realistic, monkeypatch):  # noqa: F811
    """Old code: a poll after the 5 s window rebuilt (3 screens x 10 s polls over 2 min = 8 builds idle, 18 with an open
    position on this fixture). Now: one build, every poll served from it in milliseconds."""
    c, store = realistic
    seed(store, lapsed=5, pending=20)
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    calls = _count_builds(monkeypatch)
    etags = {}
    for when, screen in sorted((s * 3.0 + k * 10.0, s) for s in range(3) for k in range(3)):   # 9 polls over 26 s
        clock.offset = when
        headers = {"If-None-Match": etags[screen]} if screen in etags else {}
        r = c.get(MONITOR, params={"view": "desk"}, headers=headers)
        assert r.status_code in (200, 304)
        etags[screen] = r.headers["etag"]
    assert len(calls) == 1
    import time
    time.sleep(desk_snapshot.PUSH_COALESCE_SECONDS * 4)   # a build announces no change of its own: no push build follows
    assert len(calls) == 1
    snap = c.get(MONITOR, params={"view": "desk"}).json()["snapshot"]
    assert snap["built_at"] and snap["age_seconds"] >= 26 and snap["version"]


def test_snapshot_a_change_hint_or_a_router_write_makes_the_next_read_current(realistic, monkeypatch):  # noqa: F811
    c, store = realistic
    _, pending = seed(store, lapsed=0, pending=3)
    calls = _count_builds(monkeypatch)
    first = c.get(MONITOR, params={"view": "desk"}).json()
    assert pending[0] in {i["event_id"] for i in first["queue"]["items"] + first["queue"]["blocked"]}
    store.inbox.lapse(pending[0], "SIMULATED lapse")              # a committed write -> inbox_changed hint
    after = c.get(MONITOR, params={"view": "desk"}).json()
    assert pending[0] not in {i["event_id"] for i in after["queue"]["items"] + after["queue"]["blocked"]}
    builds = len(calls)
    assert builds == 2
    assert c.post("/api/ideas/links/nope/skip", json={}).status_code == 404   # through the router: a write
    assert c.get(MONITOR, params={"view": "desk"}).status_code == 200 and len(calls) == builds + 1


def test_snapshot_quote_ages_are_computed_at_serve_time(realistic, monkeypatch):  # noqa: F811
    """A snapshot never shows an open position's quote younger than it is: the age grows by the seconds since the
    build, and a FRESH quote served after it passed monitoring.quote_stale_seconds is STALE."""
    c, store = realistic
    tracker = Tracker()
    tracker.items = [position("p1", "X26OCT100CE", "09:20", ltp=11.0)]
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    monkeypatch.setattr(monitor, "clock", lambda: tracker.sync.replace(second=10))   # quote 10 s old at the build
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    monkeypatch.setattr(monitor_view, "MONITOR_PRICE_REFRESH_SECONDS", 1000.0)   # no refresh inside this test
    calls = _count_builds(monkeypatch)
    first = c.get(MONITOR).json()
    row = first["active"][0]
    limit = first["config"]["quote_stale_seconds"]
    assert row["quote_age_seconds"] == 10.0 and row["quote_state"] == "FRESH" and first["snapshot"]["age_seconds"] == 0
    clock.offset = 7.4
    later = c.get(MONITOR)
    body = later.json()
    assert body["active"][0]["quote_age_seconds"] == 17.0 and body["active"][0]["quote_state"] == "FRESH"
    assert body["snapshot"]["age_seconds"] == 7 and later.headers["x-monitor-snapshot-age"] == "7"
    assert later.headers["x-monitor-built-at"] == first["snapshot"]["built_at"]
    alerts = c.get(MONITOR, params={"view": "alerts"}).json()["active"][0]   # the compact rows age the same way
    assert alerts["quote_age_seconds"] == 17.0 and alerts["quote_stale"] is False
    clock.offset = limit                                           # 10 s + limit: past the stale limit
    stale = c.get(MONITOR).json()["active"][0]
    assert stale["quote_age_seconds"] == 10.0 + limit and stale["quote_state"] == "STALE" and stale["quote_stale"] is True
    assert len(calls) == 1


def test_snapshot_open_position_window_rebuilds_and_never_serves_past_it(realistic, monkeypatch):  # noqa: F811
    c, store = realistic
    tracker = Tracker()
    tracker.items = [position("p1", "X26OCT100CE", "09:20", ltp=11.0)]
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    monkeypatch.setattr(monitor_view, "MONITOR_PRICE_REFRESH_SECONDS", 15.0)
    assert c.get(MONITOR).json()["active"][0]["ltp"] == 11.0
    tracker.items = [position("p1", "X26OCT100CE", "09:20", ltp=12.5)]   # prices move without a change hint
    clock.offset = 14.0
    assert c.get(MONITOR).json()["active"][0]["ltp"] == 11.0          # inside the price window: the snapshot
    clock.offset = 15.5
    assert c.get(MONITOR).json()["active"][0]["ltp"] == 12.5          # past it: never served, rebuilt


def test_snapshot_push_build_announces_once_and_our_own_push_never_rebuilds():
    """The bus listener: a hint while a screen reads the key builds once (coalesced) and publishes monitor_changed when
    the version changed; monitor_changed itself (and decision / ack hints) never makes the snapshot old."""
    from ideas.events import DecisionEvents
    bus = DecisionEvents()
    published: list[dict] = []
    bus.add_listener(lambda body: published.append(body) if body["type"] == "monitor_changed" else None)
    state = {"version": "v1", "builds": 0}

    async def build(key):
        state["builds"] += 1
        return {"as_of": "2026-10-05T04:35:00+00:00", "version": state["version"], "active": [],
                "config": {"poll_seconds": 15, "quote_stale_seconds": 120}}
    writes = {"generation": 0, "active": 0}
    snap = desk_snapshot.MonitorSnapshot(build, lambda r, v: dict(r), lambda e, v: (json.dumps(e).encode(), '"e"'),
                                         writes, lambda: (5.0, 30.0, None), bus)

    async def scenario():
        await snap.serve(("live", None), "desk")
        assert state["builds"] == 1
        bus.change("alert_acked", ["k"])                         # quiet hints: nothing to rebuild
        bus.change("desk_view_changed")
        await asyncio.sleep(desk_snapshot.PUSH_COALESCE_SECONDS * 2)
        assert state["builds"] == 1 and snap.current(("live", None)) is not None
        state["version"] = "v2"
        for i in range(5):                                         # a burst of hints: one build
            bus.change("inbox_changed", [f"e{i}"])
        assert snap.current(("live", None)) is None                # old at once (a GET now would wait for the build)
        await asyncio.sleep(desk_snapshot.PUSH_COALESCE_SECONDS * 4)
        assert state["builds"] == 2 and snap.current(("live", None)) is not None
        assert [p["ids"] for p in published] == [["live:all"]] and published[0]["version"] == "v2"
        await asyncio.sleep(desk_snapshot.PUSH_COALESCE_SECONDS * 2)   # our own monitor_changed rebuilt nothing
        assert state["builds"] == 2 and len(published) == 1
        body, _etag, how, meta = await snap.serve(("live", None), "desk")
        assert how == "unchanged" and meta["version"] == "v2" and b'"snapshot":' in body
    asyncio.run(scenario())


def test_snapshot_without_a_screen_a_hint_builds_nothing():
    from ideas.events import DecisionEvents
    bus = DecisionEvents()
    builds = []

    async def build(key):
        builds.append(key)
        return {"version": "v", "active": [], "config": {}}
    snap = desk_snapshot.MonitorSnapshot(build, lambda r, v: dict(r), lambda e, v: (b"{}", '"e"'),
                                         {"generation": 0, "active": 0}, lambda: (5.0, 30.0, None), bus)

    async def scenario():
        await snap.serve(("live", None), None)
        snap.viewed[("live", None)] -= desk_snapshot.VIEWER_LEASE_SECONDS + 1   # the screen left
        bus.change("new_idea", ["i1"])
        await asyncio.sleep(desk_snapshot.PUSH_COALESCE_SECONDS * 3)
        assert builds == [("live", None)]
    asyncio.run(scenario())


def test_snapshot_aged_active_is_pure_and_keeps_market_closed():
    rows = [{"key": "a", "quote_age_seconds": 100.0, "quote_state": "FRESH", "quote_stale": False},
            {"key": "b", "quote_age_seconds": 100.0, "quote_state": "MARKET_CLOSED", "quote_stale": False},
            {"key": "c", "quote_age_seconds": None, "quote_state": "STALE", "quote_stale": True}]
    out = desk_snapshot.aged_active(rows, 30, 120)
    assert out[0] == {"key": "a", "quote_age_seconds": 130.0, "quote_state": "STALE", "quote_stale": True}
    assert out[1]["quote_state"] == "MARKET_CLOSED" and out[1]["quote_stale"] is False and out[2] is rows[2]
    assert rows[0]["quote_age_seconds"] == 100.0                   # the snapshot itself is never changed
    assert desk_snapshot.aged_active(rows, 0, 120) is rows


def test_t1327_the_one_price_block_ages_with_the_snapshot():
    price = {"ltp": 33.45, "source": "KITE_WS_TICK_LAST", "age_seconds": 40.0}
    rows = [{"key": "a", "quote_age_seconds": 2.0, "quote_state": "FRESH", "price": price}]
    out = desk_snapshot.aged_active(rows, 5, 120)
    assert out[0]["price"] == {**price, "age_seconds": 45.0} and price["age_seconds"] == 40.0


def test_t3065_a_served_read_carries_the_stages_of_its_build_outside_the_body():
    from ideas import stage_timing

    async def build(_key):
        stage_timing.start()["annotate"] = 1.5
        return {"as_of": "2026-10-05T04:35:00+00:00", "version": "v1", "active": [], "config": {"poll_seconds": 15}}
    snap = desk_snapshot.MonitorSnapshot(build, lambda r, v: dict(r), lambda e, v: (json.dumps(e).encode(), '"e"'),
                                         {"generation": 0, "active": 0}, lambda: (5.0, 30.0, None), None)

    async def scenario():
        return await snap.serve(("live", None), "desk")
    body, _etag, _how, meta = asyncio.run(scenario())
    assert meta["stages"] == {"annotate": 1.5} and b"annotate" not in body
