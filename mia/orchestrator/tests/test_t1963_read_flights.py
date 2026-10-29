"""T-1963 / T-1937 (live 29 Oct 2026 09:21: Ideas p95 2.1 s, Inbox 2.2 s and Acks 0.66 s against 500 ms, while each
answers alone in 10-150 ms and the event loop never lagged over 150 ms): a Desk page load sends ~30 reads at once and
the web server and the browser ask for the same lists at the same instant. Every identical read rebuilt its list, all
of them in one Python process (one GIL), so the last answer waited for the sum of every build and even a 10 ms read
queued behind them. Identical concurrent list reads now share one build (read_flights.ReadFlights).

Every idea and row is SIMULATED; no Kite, no network, no orders. No sleeps: the build is held on an Event until the
other reads have joined it (bounded waits only)."""
from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from orchestrator import read_flights
from orchestrator.api import create_app
from orchestrator.ideas import router as ideas_router
from orchestrator.ideas.store import IdeaStore
from orchestrator.inbox import Inbox
from orchestrator.tests import test_t927_ideas_desk_list as t927
from orchestrator.tests.test_t1680_list_reads import replace_settings
from orchestrator.tests.test_t566_inbox_diet import client, seed  # noqa: F401  (pytest fixture)

READERS = 6
IDEAS = "/api/orchestrator/ideas"
INBOX = "/api/orchestrator/inbox"


# ---------------------------------------------------------------- the helper
def test_t1963_concurrent_identical_reads_share_one_build():
    async def main():
        flights = read_flights.ReadFlights()
        release, builds = asyncio.Event(), []

        async def build(tag):
            builds.append(tag)
            await release.wait()
            return f"body-{tag}"
        same = [asyncio.ensure_future(flights.run(("list", 1), lambda: build("a"))) for _ in range(READERS)]
        other = asyncio.ensure_future(flights.run(("list", 2), lambda: build("b")))   # a new store version
        for _ in range(5):
            await asyncio.sleep(0)   # let every reader reach the flight (scheduling only, no time passes)
        release.set()
        assert await asyncio.gather(*same) == ["body-a"] * READERS
        assert await other == "body-b"
        assert builds == ["a", "b"] and flights.stats == {"builds": 2, "joined": READERS - 1}
        assert flights.inflight == {}                   # nothing is kept after the build: the next read builds again
        assert await flights.run(("list", 1), lambda: build("c")) == "body-c"
    asyncio.run(main())


def test_t1963_a_failed_build_fails_every_joined_read_and_a_gone_reader_never_cancels_it():
    async def main():
        flights = read_flights.ReadFlights()
        release = asyncio.Event()

        async def failing():
            await release.wait()
            raise RuntimeError("SIMULATED store failure")
        first = asyncio.ensure_future(flights.run("k", failing))
        joined = asyncio.ensure_future(flights.run("k", failing))
        await asyncio.sleep(0)
        first.cancel()                                  # the first reader disconnects
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(RuntimeError, match="SIMULATED"):
            await joined                                # the build ran on for the other reader, its error reaches it
        assert flights.inflight == {}

        async def ok():
            return "fresh"
        assert await flights.run("k", ok) == "fresh"    # a failure is never kept
    asyncio.run(main())


# ---------------------------------------------------------------- the routes
class _CountedFlights(read_flights.ReadFlights):
    """ReadFlights that says when the expected number of reads joined the build in flight."""
    expected = READERS - 1
    all_joined = threading.Event()

    async def run(self, key, build):
        if key in self.inflight and self.stats["joined"] + 1 >= self.expected:
            type(self).all_joined.set()   # super().run counts this join before its first await
        return await super().run(key, build)


def _concurrent_gets(c: TestClient, path: str, params: dict, held: threading.Event) -> list:
    """READERS identical GETs at once; the store read they share is held until every other read joined it."""
    with ThreadPoolExecutor(READERS) as pool:
        futures = [pool.submit(c.get, path, params=params) for _ in range(READERS)]
        joined = _CountedFlights.all_joined.wait(timeout=20)
        held.set()
        answers = [f.result(timeout=60) for f in futures]
    assert joined, "the other reads never joined the build in flight (each built its own list)"
    return answers


def _hold(monkeypatch, cls, name: str, held: threading.Event) -> list:
    calls, real = [], getattr(cls, name)

    def held_read(self, *a, **k):
        calls.append(name)
        held.wait(timeout=30)   # the build stays in flight until the other reads arrived
        return real(self, *a, **k)
    monkeypatch.setattr(cls, name, held_read)
    return calls


@pytest.fixture
def counted(monkeypatch):
    """Patched before the app is built (argument order: before ``client``)."""
    monkeypatch.setattr(ideas_router, "ReadFlights", _CountedFlights, raising=False)
    _CountedFlights.all_joined = threading.Event()


def test_t1963_concurrent_identical_idea_list_reads_build_the_list_once(counted, tmp_path, monkeypatch):
    """Old code: a sync handler per read, each a cache miss rebuilding the list (READERS store reads)."""
    db = tmp_path / "orchestrator.sqlite3"
    t927.seed(db)
    held = threading.Event()
    with TestClient(create_app(replace_settings(db))) as c:
        calls = _hold(monkeypatch, IdeaStore, "ideas", held)
        params = {"mode": "live", "limit": 400, "notified_only": "true"}
        answers = _concurrent_gets(c, IDEAS, params, held)
        assert {a.status_code for a in answers} == {200}
        assert len({a.content for a in answers}) == 1 and answers[0].json()["items"]
        assert calls == ["ideas"]                       # old code: one store read per GET


def test_t1963_concurrent_identical_inbox_reads_build_the_inbox_once(counted, client, monkeypatch):  # noqa: F811
    """Old code: every GET read the rows, annotated them and counted them again (READERS row reads)."""
    c, store = client
    seed(store, lapsed=3, pending=4)
    held = threading.Event()
    calls = _hold(monkeypatch, Inbox, "items", held)
    answers = _concurrent_gets(c, INBOX, {"mode": "live"}, held)
    assert {a.status_code for a in answers} == {200}
    assert len({a.content for a in answers}) == 1 and len(answers[0].json()["items"]) == 7
    assert all("rows;dur=" in a.headers.get("server-timing", "") for a in answers)   # the build's steps, shared
    assert calls == ["items"]
