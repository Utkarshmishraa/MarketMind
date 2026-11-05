"""Perf sweep 30 Oct (T-1963, T-1891, T-2300 Ideas p95 0.8-1.4 s; T-2195, T-2239 Inbox and its history view p95
0.5-3.9 s in the session, while each answers alone in ~100-270 ms).

Root cause: the kept list body was keyed on the WHOLE store version (app.state.read_version: the change-bus sequence
plus the database file's size and mtime). Both move on writes the list does not read: every commit of a scan, monitor
state or side cap moves the file, every monitor rebuild and decision cycle moves the sequence. So in the session nearly
every Ideas / Inbox read rebuilt its list, and the builds queued on the one process's GIL with every other read.

Now (read_flights.KeptAnswers): a change hint of a type the list reads, a new IST day or a lapse falling due is built
while the read waits (a read a hint triggered never shows the list from before it); any other write is answered from the
kept body at once, for at most READ_REVALIDATE_SECONDS, while ONE background build replaces it.

SIMULATED rows only; no Kite, no network. No sleeps: builds are held on Events, clocks are fixed values."""
from __future__ import annotations

import asyncio
import threading

import pytest
from fastapi.testclient import TestClient

from ideas import read_flights
from ideas.api import create_app
from ideas.events import DecisionEvents
from ideas.http_perf import READ_REVALIDATE_SECONDS
from ideas.ideas.router import shared as router_shared
from ideas.ideas.store import IdeaStore
from ideas.inbox import Inbox
from ideas.tests import test_t927_ideas_desk_list as t927
from ideas.tests.test_t1680_list_reads import replace_settings
from ideas.tests.test_t566_inbox_diet import client, seed  # noqa: F401  (pytest fixture)

IDEAS = "/api/ideas/list"
INBOX = "/api/ideas/inbox"


# ---------------------------------------------------------------- the shared helper
def test_kept_answers_serve_the_kept_answer_on_a_soft_change_and_build_on_a_hard_one():
    async def main():
        now = {"t": 100.0}
        kept = read_flights.KeptAnswers(lambda: now["t"], keep_seconds=30.0, stale_seconds=60.0)
        builds, release = [], asyncio.Event()
        release.set()

        def builder(tag):
            async def build():
                builds.append(tag)
                await release.wait()
                return tag
            return build
        assert await kept.read("q", 1, "v1", builder("a")) == ("built", "a")
        assert await kept.read("q", 1, "v1", builder("x")) == ("kept", "a")        # same versions: no build
        release.clear()                                                              # the next build is held
        assert await kept.read("q", 1, "v2", builder("b")) == ("stale", "a")       # soft moved: answered at once
        assert await kept.read("q", 1, "v3", builder("c")) == ("stale", "a")       # one background build per query
        assert list(kept.rebuilding) == ["q"]
        release.set()
        await asyncio.gather(*kept.rebuilding.values())
        assert builds == ["a", "b"]
        assert await kept.read("q", 1, "v2", builder("y")) == ("kept", "b")
        assert await kept.read("q", 2, "v2", builder("d")) == ("built", "d")       # hard moved: the read waits
        now["t"] += 61.0
        assert await kept.read("q", 2, "v9", builder("e")) == ("built", "e")       # too old to serve stale
        assert builds == ["a", "b", "d", "e"]
    asyncio.run(main())


def test_kept_answers_a_failed_background_build_keeps_the_served_answer():
    async def main():
        errors = []
        kept = read_flights.KeptAnswers(lambda: 0.0, 30.0, 60.0, on_error=errors.append)

        async def ok():
            return "good"

        async def broken():
            raise OSError("SIMULATED database locked")
        await kept.read("q", 1, "v1", ok)
        assert await kept.read("q", 1, "v2", broken) == ("stale", "good")
        await asyncio.gather(*kept.rebuilding.values())
        assert [type(e) for e in errors] == [OSError]
        assert await kept.read("q", 1, "v2", broken) == ("stale", "good")
    asyncio.run(main())


def test_the_change_bus_names_the_last_sequence_of_each_change_type():
    bus = DecisionEvents()
    assert bus.seq_for(("new_idea", "monitor_changed")) == (0, 0)
    bus.change("new_idea", ["i1"])
    bus.change("monitor_changed", ["live:all"])
    bus.change("monitor_changed", ["live:all"])
    assert bus.seq == 3 and bus.seq_for(("new_idea", "monitor_changed")) == (1, 3)


# ---------------------------------------------------------------- the routes
class _Held:
    """A store read held until released; says whether a call has finished."""

    def __init__(self, monkeypatch, cls, name: str) -> None:
        self.calls, self.started, self.finished = 0, threading.Event(), threading.Event()
        self.release = threading.Event()
        self.release.set()
        real = getattr(cls, name)

        def held(store, *a, **k):
            self.calls += 1
            self.finished.clear()
            self.started.set()
            assert self.release.wait(timeout=10), "the held read was never released"
            try:
                return real(store, *a, **k)
            finally:
                self.finished.set()
        monkeypatch.setattr(cls, name, held)


def _unrelated_then_related(c: TestClient, path: str, params: dict, held: _Held, related: str) -> None:
    bus = c.app.state.decision_events
    first = c.get(path, params=params)
    assert first.status_code == 200 and held.calls == 1
    assert c.get(path, params=params).content == first.content and held.calls == 1      # same version: kept

    bus.change("monitor_changed", ["live:all"])       # a write this list does not read (old code: a full rebuild)
    held.release.clear()                              # any build now stays in flight until released
    held.started.clear()
    stale = c.get(path, params=params)
    assert stale.status_code == 200 and stale.content == first.content
    assert held.started.wait(timeout=10)              # the one background build runs ...
    assert held.calls == 2 and not held.finished.is_set()   # ... and the read was answered before it finished
    held.release.set()
    assert held.finished.wait(timeout=10)

    bus.change(related, ["sim0001"])                  # a change this list reads: built while the read waits
    fresh = c.get(path, params=params)
    assert fresh.status_code == 200 and held.calls == 3 and held.finished.is_set()


def test_ideas_list_answers_the_kept_body_after_an_unrelated_write_and_builds_after_a_new_idea(tmp_path,
                                                                                            monkeypatch):
    db = tmp_path / "orchestrator.sqlite3"
    t927.seed(db)
    # 5 Nov: hermetic clock. In a real market session the Desk AI pre-generation (desk_ai_router.pregenerate, T-1790)
    # looks up a new idea through IdeaStore.ideas and the counter took it for a list rebuild (the test failed only when
    # run between 09:15 and 15:40 IST). The list's own reads are what this test counts.
    import ideas.market_context as market_context
    monkeypatch.setattr(market_context, "in_session", lambda *a, **k: False)
    with TestClient(create_app(replace_settings(db))) as c:
        held = _Held(monkeypatch, IdeaStore, "ideas")
        _unrelated_then_related(c, IDEAS, {"mode": "live", "limit": 400, "notified_only": "true"}, held, "new_idea")


def test_inbox_list_answers_the_kept_body_after_an_unrelated_write_and_builds_after_an_inbox_change(client,  # noqa: F811
                                                                                                  monkeypatch):
    c, store = client
    seed(store, lapsed=3, pending=4)
    held = _Held(monkeypatch, Inbox, "items")
    _unrelated_then_related(c, INBOX, {"mode": "live", "limit": 200, "view": "history"}, held, "inbox_changed")


def test_inbox_list_past_the_window_builds_while_the_read_waits(client, monkeypatch):  # noqa: F811
    c, store = client
    seed(store, lapsed=3, pending=4)
    held = _Held(monkeypatch, Inbox, "items")
    now = {"t": 1000.0}
    monkeypatch.setattr(router_shared, "kept_clock", lambda: now["t"])
    assert c.get(INBOX, params={"mode": "live"}).status_code == 200 and held.calls == 1
    c.app.state.decision_events.change("monitor_changed", ["live:all"])
    now["t"] += READ_REVALIDATE_SECONDS              # a display quote in the kept body is now as old as a 304 allows
    assert c.get(INBOX, params={"mode": "live"}).status_code == 200
    assert held.calls == 2 and held.finished.is_set()


@pytest.mark.parametrize("types", ["IDEAS_CHANGE_TYPES", "INBOX_CHANGE_TYPES"])
def test_the_list_change_types_are_change_bus_types(types):
    from ideas import http_perf
    from ideas.events import CHANGE_TYPES
    assert set(getattr(http_perf, types)) <= CHANGE_TYPES
