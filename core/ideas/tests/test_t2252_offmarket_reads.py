"""T-2252 / T-2216 / T-2274: off-market reads never wait for a build of sources that cannot change.

Root cause (perf probe 29-30 Oct 2026): the half-hourly first read of the Desk's plan (GET /premarket-plan) and of the
global alerts poll (GET /monitor?view=alerts) found their kept answer just past its window and waited for a full
build: the plan's 14 sources (the engine scanner and Insight health each up to a 3 s deadline: 3.1-3.3 s on 30 Oct
20:27-03:00 IST) and the whole /monitor build (stores, card annotation, quote and Tracker reads), although off-market
no price, scan or tick can change. Now, off-market (shared.session.quiet_since), an answer built inside the current
quiet spell is served at once while ONE background build replaces it; a write or a change hint still makes the read
wait, and in the session nothing changes. T-2274: the case-file read names its steps as Server-Timing, so the next slow
read names the input it waited for. Counted, never timed: builds the read waited for, on a fixed clock.

Every row, quote and plan input is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

from ideas import clock as clk
from ideas import premarket_plan as pp
from ideas.ideas import desk_snapshot, monitor
from ideas.tests.test_monitor_links import at
from ideas.tests.test_t1380_monitor_snapshot import FakeClock, _count_builds
from ideas.tests.test_t566_inbox_diet import seed
from ideas.tests.test_t602_monitor_diet import realistic  # noqa: F401 - fixture
from shared.observability.step_timing import parse_server_timing

MONITOR = "/api/ideas/monitor"
EVENING = at("21:00")                      # Mon 5 Oct 2026, after the F&O close: a quiet spell
IN_SESSION = at("11:00")                   # the same day, in the session
NEXT_MORNING = at("08:30", EVENING.date() + timedelta(days=1))   # before the pre-open: still the same quiet spell


async def _spin(rounds: int = 20) -> None:
    for _ in range(rounds):
        await asyncio.sleep(0)


# ------------------------------------------------------------------------------------------- T-2216 premarket plan
def _plan_scenario(built_at, read_at, age_seconds: float) -> dict:
    """A plan built at ``built_at``, read at ``read_at`` when its cache is ``age_seconds`` old; the rebuild's one source
    blocks until released. Returns whether the read answered before the source was released, and the source calls."""
    now = {"t": built_at}
    gate: dict = {}
    calls: list[str] = []

    async def contexts():
        calls.append(now["t"].isoformat())
        if "event" in gate:
            await gate["event"].wait()
        return {}

    async def scenario():
        svc = pp.PremarketPlanService({"contexts": contexts}, clock=lambda: now["t"], serve_while_rebuilding_seconds=1800.0)
        first = await svc.plan()
        svc._cached = (clk.monotonic() - age_seconds, svc._cached[1])
        now["t"] = read_at
        gate["event"] = asyncio.Event()
        read = asyncio.ensure_future(svc.plan())
        await _spin()
        answered = read.done()
        gate["event"].set()
        again = await read
        if svc._rebuild is not None:
            await svc._rebuild
        return {"answered_before_release": answered, "first": first, "again": again, "calls": list(calls)}
    return asyncio.run(scenario())


def test_t2216_off_market_a_plan_of_this_quiet_spell_is_served_at_once_at_any_age():
    """Old code: a plan 2 h old (past the 30 min window) made the read wait for every source (here: until released)."""
    out = _plan_scenario(at("19:00"), EVENING, age_seconds=7200)
    assert out["answered_before_release"] is True
    assert out["again"]["rebuilding"] is True and out["again"]["as_of"] == out["first"]["as_of"]
    assert len(out["calls"]) == 2                      # the first build and ONE background build, none by the read
    over_night = _plan_scenario(at("19:00"), NEXT_MORNING, age_seconds=13.5 * 3600)
    assert over_night["answered_before_release"] is True and over_night["again"]["rebuilding"] is True


def test_t2216_in_session_or_from_an_earlier_spell_the_read_still_waits_for_the_build():
    in_session = _plan_scenario(at("10:00"), IN_SESSION, age_seconds=3600)
    assert in_session["answered_before_release"] is False and "rebuilding" not in in_session["again"]
    before_close = _plan_scenario(at("14:00"), EVENING, age_seconds=7 * 3600)   # sources read in the session
    assert before_close["answered_before_release"] is False and "rebuilding" not in before_close["again"]


# ------------------------------------------------------------------------------------------- T-2252 /monitor snapshot
def test_t2252_off_market_alerts_poll_is_served_from_the_kept_build(realistic, monkeypatch):  # noqa: F811
    """Old code: every poll after the 30 s idle window rebuilt the whole /monitor body while it waited (here: 2 builds
    for 2 reads 10 min apart, the second read showing a new build). Now the second read is the kept build (its true
    age) and the one background build replaces it."""
    c, store = realistic
    seed(store, lapsed=5, pending=20)
    monkeypatch.setattr(monitor, "clock", lambda: EVENING)
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    calls = _count_builds(monkeypatch)
    first = c.get(MONITOR, params={"view": "alerts"}).json()
    assert len(calls) == 1
    clock.offset = 600.0
    later = c.get(MONITOR, params={"view": "alerts"})
    body = later.json()
    assert later.status_code == 200
    assert body["snapshot"]["built_at"] == first["snapshot"]["built_at"] and body["snapshot"]["age_seconds"] == 600
    assert later.headers["x-monitor-snapshot-age"] == "600"


def test_t3280_in_session_an_aged_idle_snapshot_is_served_kept_while_one_build_replaces_it(realistic, monkeypatch):  # noqa: F811
    """Until T-3280 the in-session read after the 30 s idle window waited for a full build (here: the second read showed
    a new build, age 0). Now it is the kept build with its true age; a change hint still makes it wait
    (test_t3280_monitor_aged_kept.py)."""
    c, store = realistic
    seed(store, lapsed=5, pending=20)
    monkeypatch.setattr(monitor, "clock", lambda: IN_SESSION)
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    first = c.get(MONITOR, params={"view": "alerts"}).json()
    clock.offset = 600.0
    again = c.get(MONITOR, params={"view": "alerts"}).json()
    assert again["snapshot"]["age_seconds"] == 600
    assert again["snapshot"]["built_at"] == first["snapshot"]["built_at"]


def _snapshot(bus, wall, state, gate):
    async def build(key):
        state["builds"] += 1
        if gate.get("event") is not None:
            await gate["event"].wait()
        return {"as_of": "2026-10-05T15:30:00+00:00", "version": state["version"], "active": [],
                "config": {"poll_seconds": 15, "quote_stale_seconds": 120}}
    writes = {"generation": 0, "active": 0}
    snap = desk_snapshot.MonitorSnapshot(build, lambda r, v: dict(r), lambda e, v: (json.dumps(e).encode(), '"e"'),
                                         writes, lambda: (5.0, 30.0, None), bus, wall=wall)
    return snap, writes


def test_t2252_kept_serve_counts_one_background_build_and_a_change_hint_still_waits(monkeypatch):
    from ideas.events import DecisionEvents
    bus = DecisionEvents()
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    state = {"version": "v1", "builds": 0}
    gate: dict = {}
    snap, writes = _snapshot(bus, lambda: EVENING, state, gate)
    key = ("live", None)

    async def scenario():
        await snap.serve(key, "alerts")
        clock.offset = desk_snapshot.QUIET_REBUILD_SECONDS + 60.0   # T-3589: younger kept builds start no build at all
        state["version"] = "v2"
        gate["event"] = asyncio.Event()
        read = asyncio.ensure_future(snap.serve(key, "alerts"))
        await _spin()
        assert read.done(), "an aged off-market snapshot made the read wait for a build"
        _body, _etag, how, meta = read.result()
        assert how == "kept" and meta["version"] == "v1" and meta["age_seconds"] == int(clock.offset)
        again = asyncio.ensure_future(snap.serve(key, "alerts"))   # a second read joins the same background build
        await _spin()
        assert again.done() and state["builds"] == 2
        gate["event"].set()
        await _spin()
        _b, _e, how, meta = await snap.serve(key, "alerts")
        assert how == "unchanged" and meta["version"] == "v2" and state["builds"] == 2
        gate["event"] = asyncio.Event()
        bus.change("inbox_changed", ["e1"])                        # a change it can know about: the read waits
        state["version"] = "v3"
        hinted = asyncio.ensure_future(snap.serve(key, "alerts"))
        await _spin()
        assert not hinted.done()
        gate["event"].set()
        _b, _e, how, meta = await hinted
        assert how == "rebuilt" and meta["version"] == "v3"
        writes["generation"] += 1                                  # a write through the router: the read waits too
        gate["event"] = asyncio.Event()
        written = asyncio.ensure_future(snap.serve(key, "alerts"))
        await _spin()
        assert not written.done()
        gate["event"].set()
        assert (await written)[2] == "rebuilt"
    asyncio.run(scenario())


def test_t2252_without_a_wall_clock_or_when_the_calendar_cannot_say_nothing_changes(monkeypatch):
    from ideas.events import DecisionEvents
    import shared.session
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    key = ("live", None)
    for wall in (None, lambda: EVENING):
        if wall is not None:
            monkeypatch.setattr(shared.session, "quiet_since", lambda now, schedule=None: None)   # unverified day
        state = {"version": "v1", "builds": 0}
        snap, _writes = _snapshot(DecisionEvents(), wall, state, {})
        plain = snap.build

        async def with_position(k, plain=plain):   # an open position: the T-3280 aged rule (idle builds) stays out
            return {**await plain(k), "active": [{"key": "p1", "quote_age_seconds": 1.0, "quote_state": "FRESH"}]}
        snap.build = with_position

        async def scenario(snap=snap):
            await snap.serve(key, "alerts")
            clock.offset += 600.0
            return await snap.serve(key, "alerts")
        assert asyncio.run(scenario())[2] == "rebuilt" and state["builds"] == 2


# ------------------------------------------------------------------------------------------- T-2274 case-file read
def test_t2274_case_file_read_names_its_steps_as_server_timing(realistic):  # noqa: F811
    """Old code: no Server-Timing on GET /inbox/{event_id}, so a slow case file (746 ms, 29 Oct) named no step."""
    c, store = realistic
    _, pending = seed(store, lapsed=0, pending=3)
    first = c.get(f"/api/ideas/inbox/{pending[0]}")
    assert first.status_code == 200
    steps = parse_server_timing(first.headers.get("server-timing"))
    assert {"row", "lapses", "annotate", "encode"} <= set(steps)
    assert any(name.startswith("a-") for name in steps), steps   # the annotation's own stages
    kept = c.get(f"/api/ideas/inbox/{pending[0]}")
    assert kept.json() == first.json() and set(parse_server_timing(kept.headers.get("server-timing"))) == {"cache"}
