"""T-3281 (in-app timing 9 Nov: GET /api/ideas/desk/view 541-921 ms against 500 ms, in the session only). A change hint
made the Desk view's pushed build wait for the whole monitor build (stores, card annotation, quotes: 1-5 s in the
session) while it held the view's lock, so every Desk GET in that window queued behind it although T-3314 serves a GET
the kept build. Now the pushed build is served the kept monitor build too, and the monitor build it starts announces
``monitor_changed``, which makes the next view. Counting test on mocked data with a fixed clock; SIMULATED rows only."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

from ideas import desk_view_router
from ideas.ideas import desk_snapshot
from ideas.tests.test_t3266_desk_view import FakeBus
from ideas.tests.test_t3314_desk_and_performance_reads import Clock, _snapshot


def test_a_change_hint_never_makes_desk_gets_wait_for_the_monitor_build(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    monkeypatch.setattr(desk_view_router, "monotonic", clock)
    monkeypatch.setattr(desk_snapshot, "PUSH_COALESCE_SECONDS", 0.0)
    settle = desk_view_router.COALESCE_SECONDS * 3      # the Desk view's push coalescing window has passed
    builds: list = []

    async def run():
        gate, bus, writes = asyncio.Event(), FakeBus(), {"generation": 0, "active": 0}
        snap = _snapshot(builds, gate, bus, writes)
        view = desk_view_router.DeskView(snap.latest, bus)
        first = await view.serve()
        bus.change("idea_state", ["I-1"])              # a new idea state: the monitor and the Desk view rebuild
        await asyncio.sleep(settle)                    # both pushes ran; the monitor build is held
        try:   # old code: the pushed Desk build held the lock waiting for the held monitor build (timed out here)
            served = await asyncio.wait_for(asyncio.gather(*[view.serve() for _ in range(3)]), 2)
        finally:
            gate.set()
        await asyncio.gather(*[f.task for f in snap.flights.values()])
        await asyncio.sleep(settle)                    # monitor_changed -> the Desk view's pushed next build
        return first, served, snap, view
    first, served, snap, view = asyncio.run(run())
    assert all(entry is first for entry in served)     # the kept view, at once
    assert len(builds) == 2                            # one build at start, ONE for the hint
    assert view.entry["inputs"][0] == "m2"             # the hint's monitor build reached the Desk view by push
    assert view.stats["builds"] == 2                   # monitor_changed -> one new view (same rows: same version)


def test_t3461_an_idea_click_never_waits_for_the_monitor_build(monkeypatch):
    """T-3461 (in-app timing 13 Nov: GET /api/ideas/desk/idea/{event_id} 531 ms against 500 ms, in the session): the
    selected idea's case read asked the monitor snapshot to wait for a due build (1-5 s in the session), although the
    Desk it was clicked on shows the kept build. Now it is served the kept build at once; an idea the kept build does
    not have waits for the newest build before it is answered 404."""
    clock = Clock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    monkeypatch.setattr(desk_view_router, "monotonic", clock)
    monkeypatch.setattr(desk_snapshot, "PUSH_COALESCE_SECONDS", 0.0)
    builds: list = []

    async def run():
        gate, bus, writes = asyncio.Event(), FakeBus(), {"generation": 0, "active": 0}
        snap = _snapshot(builds, gate, bus, writes)
        view = desk_view_router.DeskView(snap.latest, bus)
        await view.serve()
        bus.change("idea_state", ["I-1"])              # a change hint (every few seconds in the session): a build is due
        await asyncio.sleep(desk_view_router.COALESCE_SECONDS * 3)   # its build started and is held
        try:   # old code: the click waited for the held monitor build (timed out here)
            raw = await asyncio.wait_for(view.idea("O1"), 2)
            gone = asyncio.ensure_future(view.idea("NOPE"))
            await asyncio.sleep(0.05)
            waiting = not gone.done()                   # an unknown idea waits for the newest build
        finally:
            gate.set()
        with pytest.raises(HTTPException) as missing:
            await gone
        await asyncio.gather(*[f.task for f in snap.flights.values()])
        return raw, waiting, missing.value.status_code
    raw, waiting, status = asyncio.run(run())
    assert json.loads(raw)["idea"]["idea_id"] == "I-O1"
    assert (waiting, status, len(builds)) == (True, 404, 2)
