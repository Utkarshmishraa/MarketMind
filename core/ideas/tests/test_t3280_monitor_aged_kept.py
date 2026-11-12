"""T-3280 / T-3300: a screen's GET /monitor (and ?view=alerts) read of a build that only aged past the 30 s idle window is
served the kept build while one background build replaces it, and alert delivery to the screen is not slower.

Root cause (perf capture 9-11 Nov 2026: 0.6-2.0 s in session against 500 ms): with no open position a build is current for
the 30 s idle window only, and the visible tab's read after it waited for a full build (stores, card annotation, quotes)
although nothing announced a change. A new alert always comes with a change hint (alert_raised, inbox / idea changes),
and the screen re-reads on that hint and on the build's ``monitor_changed`` (web useGlobalAlerts); so the read after a
hint still waits for the build, exactly as before, and an aged read's background build announces ``monitor_changed``.
Counted, never timed: whether a read answered before its build was released, on a fixed clock. SIMULATED rows only."""
from __future__ import annotations

import asyncio

from ideas.events import DecisionEvents
from ideas.ideas import desk_snapshot
from ideas.tests.test_t1380_monitor_snapshot import FakeClock
from ideas.tests.test_t2252_offmarket_reads import IN_SESSION, _snapshot, _spin

KEY = ("live", None)


def _setup(monkeypatch, active=None):
    bus = DecisionEvents()
    clock = FakeClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    state = {"version": "v1", "builds": 0}
    gate: dict = {}
    snap, writes = _snapshot(bus, lambda: IN_SESSION, state, gate)
    if active is not None:
        real = snap.build

        async def with_position(key):
            return {**await real(key), "active": active}
        snap.build = with_position
    published: list = []
    bus.add_listener(lambda body: body.get("type") == "monitor_changed" and published.append(body.get("version")))
    return snap, writes, state, gate, clock, published, bus


def test_an_aged_in_session_read_is_served_kept_and_its_build_announces_the_new_body(monkeypatch):
    """Old code: the read after the idle window waited for the build (not done before the release)."""
    snap, _writes, state, gate, clock, published, _bus = _setup(monkeypatch)

    async def scenario():
        await snap.serve(KEY, "alerts")
        clock.offset = 31.0                                      # past the 30 s idle window, nothing announced
        state["version"] = "v2"
        gate["event"] = asyncio.Event()
        read = asyncio.ensure_future(snap.serve(KEY, "alerts"))
        await _spin()
        assert read.done(), "an aged in-session snapshot made the screen's read wait for a build"
        _b, _e, how, meta = read.result()
        assert how == "kept" and meta["version"] == "v1" and meta["age_seconds"] == 31
        assert state["builds"] == 2 and published == []         # one background build, not yet done
        gate["event"].set()
        await _spin()
        assert published == ["v2"]                               # the screen re-reads on monitor_changed
        _b, _e, how, meta = await snap.serve(KEY, "alerts")
        assert how == "unchanged" and meta["version"] == "v2" and state["builds"] == 2
        assert snap.stats["aged_kept"] == 1
    asyncio.run(scenario())


def test_a_new_alert_reaches_the_screen_as_before_the_read_after_its_hint_waits_for_the_build(monkeypatch):
    """Alert delivery: the screen's read after alert_raised gets the build holding the alert, the moment that build is
    done (never a kept body without it), as old code did; an aged build with a hint is not served kept either."""
    snap, _writes, state, gate, clock, _published, bus = _setup(monkeypatch)

    async def scenario():
        await snap.serve(KEY, "alerts")
        for age in (0.0, 31.0):                                  # inside and past the idle window
            clock.offset += age
            gate["event"] = asyncio.Event()
            state["version"] = f"alert-{age}"
            bus.change("alert_raised", ["idea-1"])
            read = asyncio.ensure_future(snap.serve(KEY, "alerts"))
            await _spin()
            assert not read.done(), "a read after a new alert's hint was served a body without the alert"
            gate["event"].set()
            _b, _e, how, meta = await read
            assert how == "rebuilt" and meta["version"] == f"alert-{age}"
        assert snap.stats.get("aged_kept", 0) == 0               # the same on the code before T-3280
    asyncio.run(scenario())


def test_an_open_position_or_a_write_still_makes_the_aged_read_wait(monkeypatch):
    position = [{"key": "p1", "quote_age_seconds": 1.0, "quote_state": "FRESH"}]
    snap, writes, state, gate, clock, _published, _bus = _setup(monkeypatch, active=position)

    async def scenario():
        await snap.serve(KEY, "alerts")
        clock.offset = 31.0                                      # past the price window (poll_seconds 15)
        gate["event"] = asyncio.Event()
        read = asyncio.ensure_future(snap.serve(KEY, "alerts"))
        await _spin()
        assert not read.done()                                   # prices move without a hint: rebuilt
        gate["event"].set()
        assert (await read)[2] == "rebuilt"
    asyncio.run(scenario())

    snap, writes, state, gate, clock, _published, _bus = _setup(monkeypatch)

    async def written():
        await snap.serve(KEY, "alerts")
        clock.offset = 31.0
        writes["generation"] += 1                                # an approve / link / scan write since the build
        gate["event"] = asyncio.Event()
        read = asyncio.ensure_future(snap.serve(KEY, "alerts"))
        await _spin()
        assert not read.done()
        gate["event"].set()
        assert (await read)[2] == "rebuilt"
    asyncio.run(written())
