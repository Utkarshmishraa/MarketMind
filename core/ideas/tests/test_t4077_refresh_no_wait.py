"""T-4077 (16-17 Nov: Ideas refreshes of 5-7 s while the trades service or Insight /health was slow, 10-17 s at a restart,
one 10.6 s SQLite stall nobody could name): the refresh never waits on a slow Tracker read or quote-feed check (it shows
the last good answer labelled with its time, or says it is not read yet), the worker pass still waits for a fresh read,
the first slow pass waits for the start-up warm, and a slow database block names its table and what it waited on.
Fake slow upstreams (events never set), a fixed clock; structure, not timing. SIMULATED; no Kite, no orders."""
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from ideas.ideas import liquidity, monitor, monitor_build
from ideas.read_flights import LastGood
from ideas.tests.test_monitor_links import Tracker, _no_gate, at, env, position  # noqa: F401 - env is a fixture

URL = "http://tracker.test"


class SlowTracker(Tracker):
    """Answers like Tracker until ``slow`` is set; then every read waits for ``release`` (never set unless asked)."""

    def __init__(self):
        super().__init__()
        self.slow, self.release, self.calls = False, asyncio.Event(), 0

    async def __call__(self, url, timeout):
        self.calls += 1
        if self.slow:
            await self.release.wait()
        return await super().__call__(url, timeout)


def _get_build(store):
    return monitor_build.build_monitor(store, URL, (None, None), _no_gate, now=at("10:05"))


def test_a_slow_tracker_read_shows_the_last_good_positions_labelled_and_identical(env, monkeypatch):  # noqa: F811
    store, _ = env
    tracker = SlowTracker()
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    monkeypatch.setattr(monitor, "clock", lambda: at("10:05"))

    async def run():
        fresh = await _get_build(store)
        tracker.slow = True
        monkeypatch.setattr(monitor, "TRACKER_WAIT_S", 0.0)
        # old code: the build awaited the Tracker read (here: forever; live: tracker_timeout_seconds, 5 s)
        kept = await asyncio.wait_for(_get_build(store), 30)
        return fresh, kept
    fresh, kept = asyncio.run(run())
    assert "active_read" not in fresh and fresh["active_reason"] is None
    assert kept["active"] == fresh["active"] and kept["counts"] == fresh["counts"]   # the same positions, never empty
    assert kept["active_reason"] is None
    assert kept["active_read"] == {"state": "LAST_GOOD", "read_at": monitor._iso(at("10:05")),
                                   "words": "positions as of 10:05, the trades service is slow"}
    assert kept["version"] != fresh["version"]   # the label is part of what the page draws
    assert tracker.calls == 2   # one read per build; the slow one goes on behind


def test_a_slow_tracker_with_nothing_kept_says_not_read_never_empty(env, monkeypatch):  # noqa: F811
    store, _ = env
    tracker = SlowTracker()
    tracker.slow = True
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    monkeypatch.setattr(monitor, "TRACKER_WAIT_S", 0.0)
    body = asyncio.run(asyncio.wait_for(_get_build(store), 30))
    assert body["active"] is None and body["counts"]["active"] is None   # unknown, not "no positions"
    assert body["active_reason"] == "positions not read yet: the trades service is slow to answer"
    assert "active_read" not in body


def test_a_fast_failure_is_shown_as_before_not_hidden_by_an_older_answer(env, monkeypatch):  # noqa: F811
    store, tracker = env
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]

    async def run():
        await _get_build(store)
        tracker.items = None   # the Tracker answers at once: unreachable
        return await _get_build(store)
    body = asyncio.run(run())
    assert body["active"] is None and body["active_reason"] == "Trade Tracker unreachable (ConnectError)"
    assert "active_read" not in body


def test_the_worker_pass_always_waits_for_its_own_fresh_read(env, monkeypatch):  # noqa: F811
    """Gates, links and the monitoring alert read positions only on the worker pass: never the last good answer."""
    store, tracker = env

    async def never(*args, **kwargs):
        raise AssertionError("the worker pass must not take the no-wait read")
    monkeypatch.setattr(monitor, "tracker_positions_no_wait", never)
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]
    body = asyncio.run(monitor_build.build_monitor(store, URL, (None, None), _no_gate, now=at("10:05"),
                                                   persist_early_exit=True))
    assert body["active"][0]["position_id"] == "p1" and "active_read" not in body


def test_last_good_joins_one_read_and_keeps_only_good_answers():
    reads, gate = [], asyncio.Event()

    async def fetch():
        reads.append(1)
        await gate.wait()
        return ("body", None)

    async def run():
        kept = LastGood(lambda: "10:05", good=lambda a: a[0] is not None)
        first = await asyncio.gather(kept.read(fetch, 0.0), kept.read(fetch, 0.0))
        gate.set()
        fresh = await kept.read(fetch, 30)   # joins the read in flight, which now answers
        return first, fresh, kept.kept
    first, fresh, held = asyncio.run(run())
    assert first == [("none", None, None), ("none", None, None)] and len(reads) == 1
    assert fresh == ("fresh", ("body", None), None) and held == (("body", None), "10:05")


def test_the_quote_feed_state_never_waits_on_a_slow_health_check(monkeypatch):
    calls, gate = [], asyncio.Event()
    ok = {"state": "OK", "token_state": "VALID", "detail": "option quotes available", "login": None}

    async def health(client_factory=None):
        calls.append(1)
        if len(calls) > 1:
            await gate.wait()
        return ok
    monkeypatch.setattr(liquidity, "quote_feed_state", health)
    monkeypatch.setattr(liquidity.clk, "now", lambda tz=None: at("10:05"))

    async def run():
        first = await liquidity.quote_feed_no_wait()
        monkeypatch.setattr(liquidity, "QUOTE_FEED_WAIT_S", 0.0)
        # old code (quote_feed_state in the refresh): waited for the /health read, here forever, live 2 s
        return first, await asyncio.wait_for(liquidity.quote_feed_no_wait(), 30)
    first, slow = asyncio.run(run())
    assert first == ok
    assert slow == {**ok, "checked": "last checked at 10:05: the Insight data service is slow to answer"}
    liquidity.QUOTE_FEED.reset()

    async def hanging(client_factory=None):
        await asyncio.Event().wait()

    async def nothing_known():
        monkeypatch.setattr(liquidity, "quote_feed_state", hanging)
        return await asyncio.wait_for(liquidity.quote_feed_no_wait(), 30)
    unknown = asyncio.run(nothing_known())
    assert unknown["state"] == "UNKNOWN" and "not checked yet" in unknown["detail"]


def test_the_refresh_reads_the_no_wait_quote_feed():
    import inspect
    from ideas.ideas.router import monitor_view
    source = inspect.getsource(monitor_view)
    assert "liquidity.quote_feed_no_wait()" in source and "quote_feed_state()" not in source


def test_the_first_slow_pass_waits_for_the_start_up_warm(monkeypatch):
    from ideas.ideas import service as service_module
    order, held, release = [], asyncio.Event(), asyncio.Event()

    class Stop(Exception):
        pass

    async def hold():
        order.append("hold")
        held.set()
        await release.wait()
        order.append("warm done")

    async def slow_pass():
        order.append("slow pass")

    async def stop(_seconds):
        raise Stop
    monkeypatch.setattr(service_module.clk, "sleep", stop)
    svc = service_module.IdeasService.__new__(service_module.IdeasService)
    svc.tuning = SimpleNamespace(slow_interval_s=300, bar_settle_s=0)
    svc.clock = lambda: at("10:05")
    svc._credentials_ready = lambda: True
    svc.slow_pass = slow_pass
    svc.state = {}
    svc.slow_hold = hold

    async def run():
        task = asyncio.ensure_future(svc._slow_loop())
        await held.wait()
        before = list(order)
        release.set()
        with pytest.raises(Stop):
            await task
        return before
    before = asyncio.run(run())
    assert before == ["hold"]                     # old code: the slow pass ran at once, beside the warm
    assert order == ["hold", "warm done", "slow pass"]


def test_wait_settled_returns_when_the_warm_pass_ends():
    from shared.startup_warm import StartupWarm

    async def run():
        warm = StartupWarm(20.0, (("a", "/a"),), on=True)
        await warm.wait_settled()   # never started: no hold
        warm.task = asyncio.get_running_loop().create_future()
        waiter = asyncio.ensure_future(warm.wait_settled())
        await asyncio.wait({waiter}, timeout=0)
        pending = not waiter.done()
        warm.task.set_result(None)
        await waiter
        return pending
    assert asyncio.run(run()) is True
    off = StartupWarm(20.0, (("a", "/a"),), on=False)
    off.task = None
    asyncio.run(off.wait_settled())


def test_a_slow_database_block_names_its_table_and_wait_never_its_values(tmp_path, monkeypatch, caplog):
    from shared.observability import sqlite_pool
    monkeypatch.setattr(sqlite_pool, "SLOW_WARN_S", 0.0)   # every block counts as slow
    path = tmp_path / "t.sqlite3"
    with sqlite_pool.pooled_connection(path) as conn:
        conn.execute("CREATE TABLE idea_feed (k TEXT)")
    with caplog.at_level(logging.WARNING, logger=sqlite_pool.__name__):
        with sqlite_pool.pooled_connection(path) as conn:
            conn.execute("SELECT k FROM idea_feed WHERE k = 'secret-value-123'").fetchall()
    lines = [r.getMessage() for r in caplog.records
             if r.getMessage().startswith("sqlite_slow") and "statement=select" in r.getMessage()]
    assert len(lines) == 1, lines                 # old code: nothing below a 5 s held write
    line = lines[0]
    for part in ("database=t.sqlite3", "statement=select", "table=idea_feed", "statement_s=", "working_s=",
                 "waiting_s=", "in_write=no", "wal_mb="):
        assert part in line, line
    assert "secret-value-123" not in line
    assert sqlite_pool.slow_fields('INSERT INTO "bar_cache_bars" VALUES (1)') == ("insert", "bar_cache_bars")
    assert sqlite_pool.slow_fields("") == ("?", "?")
    from shared.observability import console_text
    assert "sqlite_slow" in console_text.PHRASES
