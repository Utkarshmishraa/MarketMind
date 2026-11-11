"""T-3314 (slow list 11 Nov 2026: GET /api/ideas/desk/view p95 8.0 s with p50 15 ms; GET /api/ideas/performance p95
2.6 s with p50 935 ms). Counting tests on mocked data, no timings:

* the Desk view's GET waited for a whole monitor build whenever the kept one had only aged (30 s idle window) or been
  hinted; now it is served the kept build and ONE background build runs behind it (a write since still waits);
* the Desk's other-day reads looked their source route up in ``app.routes`` only; FastAPI 0.137 keeps an included
  router as one entry, so the lookup raised StopIteration in a worker thread and the read hung for ever;
* the performance matrix was scored again after every ledger write (the ledger is written all day); now it is served
  kept while ONE background scoring replaces it.
SIMULATED rows only; no Kite, no orders."""
from __future__ import annotations

import asyncio
import threading

from fastapi import APIRouter, FastAPI

from ideas import desk_view_days, desk_view_router, http_perf, paper_ledger as pl, performance
from ideas.ideas import desk_snapshot
from ideas.paper_ledger_router import build_router as build_ledger_router
from ideas.tests.test_t3266_desk_view import FakeBus, monitor_result


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _snapshot(builds: list, gate: asyncio.Event, bus, writes: dict) -> desk_snapshot.MonitorSnapshot:
    async def build(_key):
        builds.append(1)
        if len(builds) > 1:
            await gate.wait()          # a slow monitor build (stores, card annotation, quotes): held until released
        return monitor_result(version=f"m{len(builds)}", active=[])
    return desk_snapshot.MonitorSnapshot(build, lambda result, view: result, lambda enc, view: (b"{}", "e"), writes,
                                         lambda: (5.0, 30.0, None), bus)


def test_desk_get_is_served_the_kept_monitor_build_while_one_build_runs_behind(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    monkeypatch.setattr(desk_view_router, "monotonic", clock)
    builds: list = []

    async def run():
        gate, bus, writes = asyncio.Event(), FakeBus(), {"generation": 0, "active": 0}
        snap = _snapshot(builds, gate, bus, writes)
        view = desk_view_router.DeskView(snap.latest, bus)
        first = await view.serve()
        clock.now += 120.0                              # the Desk's safety re-read, past the 30 s idle window
        try:   # old code: the GET waited for the held monitor build (timed out here)
            served = await asyncio.wait_for(asyncio.gather(*[view.serve() for _ in range(3)]), 2)
        finally:
            gate.set()
        await asyncio.gather(*[f.task for f in snap.flights.values()])
        return first, served, snap
    first, served, snap = asyncio.run(run())
    assert all(entry is first for entry in served)     # the kept view, at once
    assert len(builds) == 2                            # one build at start, ONE behind the reads
    assert snap.stats["pushed_kept"] == 3


def test_desk_get_after_a_write_still_waits_for_its_build(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    monkeypatch.setattr(desk_view_router, "monotonic", clock)
    builds: list = []

    async def run():
        gate, bus, writes = asyncio.Event(), FakeBus(), {"generation": 0, "active": 0}
        snap = _snapshot(builds, gate, bus, writes)
        view = desk_view_router.DeskView(snap.latest, bus)
        await view.serve()
        writes["generation"] += 1                       # an approve / link / scan write through the router
        pending = asyncio.ensure_future(view.serve())
        await asyncio.sleep(0.05)
        waited = not pending.done()
        gate.set()
        entry = await pending
        return waited, entry
    waited, entry = asyncio.run(run())
    assert waited and len(builds) == 2 and entry["version"]


def _app_with_included_routes() -> FastAPI:
    def day(session=None):
        return {"ideas": [], "session": str(session)}

    def report(run_id: str):
        return {"run_id": run_id, "option_lane": {"rows": [{"rule": "r1"}]}}
    router = APIRouter()   # added, not declared: the route inventory (tests/ops) counts declarations only
    router.add_api_route(desk_view_days.STORY_PATH, day, methods=["GET"])
    router.add_api_route(desk_view_days.REPORT_PATH, report, methods=["GET"])
    inner = APIRouter()
    inner.include_router(router)
    app = FastAPI()
    app.include_router(inner)                           # nested twice, as the ideas router's own sub-routers are
    return app


def test_other_day_readers_find_routes_of_included_routers():
    app = _app_with_included_routes()
    story = desk_view_days.story_reader(app)("2026-11-11")       # old code: StopIteration
    report, lane = desk_view_days.replay_reader(app)("run-1")
    assert story["session"] == "2026-11-11" and report["run_id"] == "run-1" and lane == [{"rule": "r1"}]


def test_a_missing_route_raises_lookup_error_never_stop_iteration():
    try:
        http_perf.route_at(FastAPI(), "/api/ideas/nowhere")
    except LookupError:
        return
    raise AssertionError("route_at found a route that does not exist")


def test_start_up_warm_reaches_routes_of_included_routers(monkeypatch):
    import fastapi.routing
    seen = []
    monkeypatch.setattr(fastapi.routing, "_extract_endpoint_context", lambda call: seen.append(call.__name__), raising=False)
    assert http_perf.warm_endpoint_sources(_app_with_included_routes()) >= 2
    assert {"day", "report"} <= set(seen)


def test_performance_matrix_is_rescored_behind_the_read_not_on_it(tmp_path, monkeypatch):
    ledger = pl.PaperLedger(tmp_path / "ledger.sqlite3")
    ledger.database_path.write_bytes(b"")
    on_path, gate = [], threading.Event()

    def scoring(store):
        on_path.append(1)
        if len(on_path) > 1:
            gate.wait(10)                               # a slow scoring of the grown ledger: held until released
        return {"status": "OK", "n": len(on_path)}
    monkeypatch.setattr(performance, "performance_view", scoring)
    router = build_ledger_router("unused.sqlite3", ledger)

    async def run():
        first = await router.read_matrix()
        await asyncio.to_thread(ledger.database_path.write_bytes, b"written")   # the ledger moves all day
        try:   # old code: every read after the write scored the ledger again on the reader's path
            served = await asyncio.wait_for(asyncio.gather(*[router.read_matrix() for _ in range(4)]), 2)
        finally:
            gate.set()
        await asyncio.gather(*router.kept_scores.rebuilding.values())
        return first, served
    first, served = asyncio.run(run())
    assert all(body == first for body in served)
    assert len(on_path) == 2                            # one scoring at start, ONE behind the reads
