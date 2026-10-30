"""T-2279 (perf probe 29 Oct: session outcomes p95 4.5 s, over its 500 ms budget even at night).

Root cause: the kept report was keyed on app.state.read_version, which moves on EVERY write to the decisions database
(any idea of any session, the inbox, monitor state), so in the session nearly every read found a new version and waited
for the full ~1 MB rebuild. Now a kept report younger than SERVE_STALE_SECONDS is answered at once while one background
build replaces it. Fixed monotonic clock, a stand-in build held on an Event (no sleeps), SIMULATED rows, no network."""
from __future__ import annotations

import asyncio
import threading

import httpx
from fastapi import FastAPI

from orchestrator import session_outcomes as so
from orchestrator import session_outcomes_router as sor

OUTCOMES = "/api/orchestrator/session-outcomes"


def harness(monkeypatch):
    state = {"version": 1, "now": 1000.0, "builds": 0, "hold": None}

    def build(store, date, costs, limit, positions=None, positions_reason=None):
        state["builds"] += 1
        n = state["builds"]
        gate = state["hold"]
        if gate is not None:
            assert gate.wait(5.0), "the held build was never released"
        return {"as_of": f"build-{n}", "items": [{"idea_id": f"I{n}"}], "summary": {}}

    async def positions(url):
        return [], None

    monkeypatch.setattr(so, "build", build)
    monkeypatch.setattr(sor, "_positions", positions)
    monkeypatch.setattr(sor, "_costs", lambda: None)
    monkeypatch.setattr(sor.clk, "monotonic", lambda: state["now"])
    router = sor.build_router(store=object())
    app = FastAPI()
    app.include_router(router)
    app.state.read_version = lambda: state["version"]
    return state, router, app


def test_a_read_after_an_unrelated_write_answers_the_kept_report_without_waiting_for_a_build(monkeypatch):
    state, router, app = harness(monkeypatch)

    async def reads():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            first = await c.get(OUTCOMES)
            assert first.json()["as_of"] == "build-1" and "build;dur=" in first.headers["Server-Timing"]

            state["version"], state["now"] = 2, 1010.0      # an unrelated idea write moves the store version
            state["hold"] = threading.Event()               # the next build cannot finish until released
            second = await c.get(OUTCOMES)                  # old code waited here for the held rebuild
            assert second.json()["as_of"] == "build-1" and "stale;dur=" in second.headers["Server-Timing"]
            assert len(router.rebuilding) == 1               # one background build replaces it

            state["version"] = 3                             # another write while that build runs: no second build
            third = await c.get(OUTCOMES)
            assert third.json()["as_of"] == "build-1" and len(router.rebuilding) == 1

            state["hold"].set()
            await asyncio.gather(*router.rebuilding.values())
            assert state["builds"] == 2 and not router.rebuilding

            state["hold"] = None                             # version 3: the newest kept report, one more build
            newest = await c.get(OUTCOMES)
            assert newest.json()["as_of"] == "build-2" and "stale;dur=" in newest.headers["Server-Timing"]
            await asyncio.gather(*router.rebuilding.values())
            kept = await c.get(OUTCOMES)                     # same version, inside KEEP_SECONDS: no build at all
            assert kept.json()["as_of"] == "build-3" and "kept;dur=" in kept.headers["Server-Timing"]
            assert state["builds"] == 3

            state["version"], state["now"] = 4, 1010.0 + sor.SERVE_STALE_SECONDS + 1   # too old to serve: wait
            waited = await c.get(OUTCOMES)
            assert waited.json()["as_of"] == "build-4" and "build;dur=" in waited.headers["Server-Timing"]
            assert not router.rebuilding and state["builds"] == 4

    asyncio.run(reads())


def test_a_failed_background_build_keeps_the_served_report(monkeypatch):
    state, router, app = harness(monkeypatch)

    async def reads():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            await c.get(OUTCOMES)
            monkeypatch.setattr(so, "build", lambda *a, **k: (_ for _ in ()).throw(OSError("database locked")))
            state["version"], state["now"] = 2, 1010.0
            stale = await c.get(OUTCOMES)
            await asyncio.gather(*router.rebuilding.values())
            again = await c.get(OUTCOMES)
            await asyncio.gather(*router.rebuilding.values())
            assert stale.status_code == again.status_code == 200
            assert stale.json()["as_of"] == again.json()["as_of"] == "build-1"

    asyncio.run(reads())
