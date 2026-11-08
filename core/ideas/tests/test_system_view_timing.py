"""The System page's prepared views, timed (T-3274): a read answers from memory, never waiting for a build. These assert
wall-clock bounds, so the release gate runs them in its serial phase."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from ideas.system_view import parts as parts_mod
from ideas.system_view.prepared import AVAILABLE, UNAVAILABLE, Part, Prepared
from ideas.tests.test_system_view import Clock, counting, run

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time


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
