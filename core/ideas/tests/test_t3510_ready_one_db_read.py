"""T-3510 (round 2b review, 13 Nov 2026): /health/ready read the database with wait_for(to_thread(repo.readable), 2 s).
A thread cannot be cancelled, so each probe that timed out left its read running and the next probe started another
one behind it (a slow disk piled up threads, one per probe). Now only ONE readiness database read is in flight: a probe
that arrives while it runs joins it. SIMULATED store; the read is held on an Event (no sleeps; the 2 s probe timeout
is the route's own bound)."""
from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from ideas.storage import Repository
from ideas.tests.test_t2198_startup_warm import _app


def test_a_probe_joins_the_database_read_in_flight(tmp_path, monkeypatch):
    held, calls = threading.Event(), []

    def slow_readable(self, timeout=0.5):
        calls.append(threading.get_ident())
        held.wait(30)                              # a disk that does not answer (released below)
        return True, None
    monkeypatch.setattr(Repository, "readable", slow_readable)
    try:
        with TestClient(_app(tmp_path / "o.sqlite3")) as c:
            for _ in range(2):
                body = c.get("/health/ready").json()
                assert body["database_readable"] is False and "2 s" in body["database_error"]
            assert len(calls) == 1                 # old code: 2 threads, one per probe
            held.set()
            for _ in range(50):                    # the held read ends; the next probe after it reads again
                if c.get("/health/ready").json()["database_readable"]:
                    break
            assert c.get("/health/ready").json()["database_readable"] is True
    finally:
        held.set()
