"""The System page's prepared views (owner 8 Nov 2026, System rebuild): built when their data changes, served from memory.

Fails on the old code: there was no prepared view; every System tab read 5-8 routes and batch-health was built on the
request (2.9 s live).
"""
from __future__ import annotations

import asyncio
import os
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas.system_view import parts as parts_mod
from ideas.system_view.prepared import AVAILABLE, UNAVAILABLE, Part, Prepared
from ideas.system_view.router import build_router


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def counting(body, *, delay=0.0, fail=None):
    calls = {"n": 0}

    async def build():
        calls["n"] += 1
        if delay:
            await asyncio.sleep(delay)
        if fail and fail(calls["n"]):
            raise RuntimeError("store unreadable")
        return {**body, "n": calls["n"]}
    return build, calls


def run(coro):
    return asyncio.run(coro)


def test_a_part_is_rebuilt_only_when_its_fingerprint_changes_or_it_is_older_than_its_max_age():
    clock, mark = Clock(), {"v": 1}
    build, calls = counting({"jobs": []})
    prepared = Prepared([Part("jobs", build, 600.0, lambda: mark["v"])], {"jobs": ("jobs",)}, clock=clock)

    async def go():
        assert await prepared.refresh() == ["jobs"]
        clock.t += 5
        assert await prepared.refresh() == []          # nothing changed: no build
        mark["v"] = 2                                   # a job ended (its state file changed)
        assert await prepared.refresh() == ["jobs"]
        clock.t += 601                                  # older than its max age
        assert await prepared.refresh() == ["jobs"]
    run(go())
    assert calls["n"] == 3


def test_a_read_is_served_from_memory_and_never_waits_for_a_slow_build():
    clock = Clock()
    build, calls = counting({"chain": "done"}, delay=0.3)
    prepared = Prepared([Part("jobs", build, 600.0)], {"jobs": ("jobs",)}, clock=clock)

    async def go():
        await prepared.refresh()
        started = time.perf_counter()
        answers = [await prepared.view("jobs") for _ in range(20)]
        return answers, time.perf_counter() - started
    answers, took = run(go())
    assert calls["n"] == 1
    assert took < 0.3                                   # 20 reads, none waits for the 0.3 s build
    part = answers[-1]["parts"]["jobs"]
    assert part["status"] == AVAILABLE and part["body"]["chain"] == "done" and part["build_ms"] is not None


def test_a_never_built_part_is_built_once_for_reads_that_arrive_together():
    build, calls = counting({"x": 1}, delay=0.05)
    prepared = Prepared([Part("board", build, 15.0)], {"health": ("board",), "kite": ("board",)})

    async def go():
        return await asyncio.gather(prepared.view("health"), prepared.view("kite"), prepared.refresh())
    health, kite, _ = run(go())
    assert calls["n"] == 1
    assert health["parts"]["board"]["body"] == kite["parts"]["board"]["body"]


def test_a_failed_build_says_why_and_keeps_the_last_good_answer():
    clock = Clock()
    build, _ = counting({"stores": [1]}, fail=lambda n: n == 2)
    prepared = Prepared([Part("storage", build, 60.0)], {"storage": ("storage",)}, clock=clock)

    async def go():
        await prepared.refresh()
        clock.t += 61
        await prepared.refresh()
        return await prepared.view("storage")
    part = run(go())["parts"]["storage"]
    assert part["status"] == UNAVAILABLE
    assert "store unreadable" in part["reason"]
    assert part["body"]["stores"] == [1]


def test_a_part_that_never_answered_has_no_body_and_a_reason():
    build, _ = counting({}, fail=lambda n: True)
    prepared = Prepared([Part("slow", build, 30.0)], {"health": ("slow",)})
    part = run(prepared.view("health"))["parts"]["slow"]
    assert part["status"] == UNAVAILABLE and part["body"] is None and part["reason"]


def test_a_view_naming_an_unknown_part_is_refused():
    with pytest.raises(ValueError):
        Prepared([], {"health": ("board",)})


def test_every_view_is_made_of_known_parts():
    assert set(parts_mod.VIEWS) == {"health", "jobs", "storage", "kite", "settings"}
    names = {n for v in parts_mod.VIEWS.values() for n in v}
    assert names == set(parts_mod.ROUTES)


def test_the_route_answers_a_view_and_refuses_an_unknown_one():
    build, _ = counting({"overall": "OK"})
    app = FastAPI()
    app.include_router(build_router(Prepared([Part("board", build, 15.0)], {"health": ("board",)})))
    with TestClient(app) as client:
        ok = client.get("/api/ideas/view/system/health")
        assert ok.status_code == 200
        body = ok.json()
        assert body["schema"] == "mm.system_view.v1" and body["parts"]["board"]["body"]["overall"] == "OK"
        assert client.get("/api/ideas/view/system/nope").status_code == 404


def test_the_owners_change_rebuilds_only_a_quick_part_of_that_view():
    build, calls = counting({"switches": {}})
    slow_build, slow_calls = counting({"jobs": []})
    prepared = Prepared([Part("switches", build, 30.0), Part("jobs", slow_build, 600.0)],
                        {"settings": ("switches", "jobs"), "health": ("jobs",)}, rebuildable=frozenset({"switches"}))
    app = FastAPI()
    app.include_router(build_router(prepared))
    with TestClient(app) as client:
        client.get("/api/ideas/view/system/settings")
        assert client.get("/api/ideas/view/system/settings?rebuild=switches").json()["parts"]["switches"]["body"]["n"] == 2
        assert client.get("/api/ideas/view/system/settings?rebuild=jobs").status_code == 422   # never a slow build on a read
        assert client.get("/api/ideas/view/system/health?rebuild=switches").status_code == 422  # not in that view
    assert slow_calls["n"] == 1


def test_the_jobs_fingerprint_changes_when_a_job_writes_its_state(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    state.write_text("{}")
    monkeypatch.setattr("jobs.jobs.load_settings", lambda: SimpleNamespace(state_file=state))
    ops = SimpleNamespace(events=lambda names, limit: [{"timestamp": "2026-11-09T10:00:00Z"}])
    ban = SimpleNamespace(loaded=lambda day: True)
    mark = parts_mod.jobs_fingerprint(ops, ban)
    first = mark()
    assert mark() == first
    os.utime(state, ns=(1, 2_000_000_000_000_000_000))
    assert mark() != first


def test_loopback_parts_read_the_services_own_route_in_process():
    app = FastAPI()
    seen = {}

    @app.get("/api/ideas/operations/slow")
    async def slow(request: __import__("fastapi").Request):
        seen["caller"] = request.headers.get("x-marketmind-caller")
        return {"items": []}

    @app.get("/api/ideas/broken")
    async def broken():
        return __import__("fastapi").responses.JSONResponse({"detail": "no"}, status_code=503)

    assert run(parts_mod.loopback_json(app, "/api/ideas/operations/slow")()) == {"items": []}
    assert seen["caller"] == parts_mod.BUILD_CALLER     # left out of the slow list (no user waited)
    with pytest.raises(RuntimeError, match="HTTP 503"):
        run(parts_mod.loopback_json(app, "/api/ideas/broken")())


def test_server_parts_say_when_the_server_did_not_answer():
    async def http_get(url, headers, timeout):
        return 502, None
    with pytest.raises(RuntimeError, match="HTTP 502"):
        run(parts_mod.server_json("/operations/batches", http_get)())


def test_the_real_service_serves_every_view_from_memory_after_its_first_build(monkeypatch, tmp_path):
    """The ideas app as deployed (its own routes as the parts, SIMULATED empty stores, no broker): each view answers
    with every part either built or saying why not; a second read rebuilds nothing and answers well under 300 ms."""
    from ideas import api
    from ideas.tests.test_runtime import make_settings
    monkeypatch.setattr(api, "load_settings", lambda: make_settings(tmp_path / "o.sqlite3", insight=False))
    monkeypatch.setattr(parts_mod, "SERVER_TIMEOUT_S", 0.5)   # no broker here: its parts say so at once
    with TestClient(api.create_app()) as client:
        for view in parts_mod.VIEWS:
            first = client.get(f"/api/ideas/view/system/{view}")
            assert first.status_code == 200, view
            built = first.json()["parts"]
            assert set(built) == set(parts_mod.VIEWS[view])
            for name, part in built.items():
                assert part["status"] in (AVAILABLE, UNAVAILABLE), (view, name)
                assert part["status"] == AVAILABLE or part["reason"], (view, name)
            started = time.perf_counter()
            again = client.get(f"/api/ideas/view/system/{view}").json()["parts"]
            assert time.perf_counter() - started < 0.3, view
            assert {n: p["built_at"] for n, p in again.items()} == {n: p["built_at"] for n, p in built.items()}, view
