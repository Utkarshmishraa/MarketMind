"""T-4037: the slow pass's CPU work never holds the event loop the Ideas page's build runs on.

Live 17 Nov 2026 the slow pass simulated each 16-symbol equity chunk (and walked the open ideas on their own levels) on
the event-loop thread, between its awaits; every read of the process, the Ideas page's build among them, waited for each
chunk to finish. Now each chunk and the own-levels walk run in a worker thread (asyncio.to_thread), on bars copied from
the cache on the loop: same function, same inputs, same order.

The tests are structural (no wall-clock timing): a fake simulation holds its chunk until the page build has answered;
on the old code the build could not run until the chunk let go. Every price is SIMULATED.
"""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from ideas.ideas import service as service_module
from ideas.tests.fake_kite import build_service

UTC = timezone.utc
NOW = datetime(2026, 10, 6, 6, 0, tzinfo=UTC)
GUARD_S = 5.0   # the old code's failure path only: the held chunk gives up so the test ends (never reached when it passes)


def _sweep_service(tmp_path, monkeypatch, symbols: list[str]):
    """The real _equity_sweep on the fake-Kite service: every fetch succeeds, the cache holds one bar list per symbol,
    and _commit records what it was given."""
    service, _, _ = build_service(tmp_path, symbols=1, watch=0, monkeypatch=monkeypatch)
    bars = {i: [SimpleNamespace(session=NOW.date(), token=i)] for i in range(len(symbols))}
    service.cache = SimpleNamespace(bars=lambda token, interval, start: list(bars[token]))

    async def prefetch(requests, now, urgent, deadline=None):
        return [True] * len(requests)
    service._prefetch = prefetch
    service._daily_many = lambda names: {s: [f"daily:{s}"] for s in names}
    committed: list[list] = []

    async def commit(collected, now, params, bars_for=None):
        committed.append(list(collected))
        return len(collected)
    service._commit = commit
    tokens = {s: i for i, s in enumerate(symbols)}
    return service, tokens, bars, committed


def test_the_page_build_answers_while_a_slow_pass_chunk_is_simulating(tmp_path, monkeypatch):
    service, tokens, _, committed = _sweep_service(tmp_path, monkeypatch, ["AAA"])
    release = threading.Event()
    order: list[str] = []

    def held_simulation(symbol, daily, intraday, minutes, sessions, params):
        order.append("pass: simulating")
        release.wait(GUARD_S)            # CPU work that lasts until the page build has answered
        order.append("pass: simulated")
        return [f"idea:{symbol}"]
    monkeypatch.setattr(service_module, "simulate_equity", held_simulation)

    async def page_build():
        """A build's shape: loop turns and worker-thread reads (monitor_build: every part through asyncio.to_thread)."""
        while not order:                 # the pass is inside its chunk
            await asyncio.sleep(0)
        for _ in range(3):
            await asyncio.to_thread(lambda: None)
        order.append("page: built" if not release.is_set() else "page: built after the pass let go")
        release.set()

    async def main():
        sweep = asyncio.ensure_future(service._equity_sweep(["AAA"], tokens, NOW, NOW, 1e18, {}))
        await asyncio.wait_for(page_build(), GUARD_S * 2)
        return await sweep

    assert asyncio.run(main()) == 1
    assert order == ["pass: simulating", "page: built", "pass: simulated"], order
    assert committed == [["idea:AAA"]]


def test_simulation_runs_off_the_loop_thread_with_the_same_inputs_in_the_same_order(tmp_path, monkeypatch):
    names = [f"S{i:02d}" for i in range(service_module.EQUITY_COMMIT_CHUNK + 5)]   # two chunks
    service, tokens, bars, committed = _sweep_service(tmp_path, monkeypatch, names)
    calls: list[tuple] = []

    def probe(symbol, daily, intraday, minutes, sessions, params):
        calls.append((symbol, daily, [b.token for b in intraday], minutes, sessions, params["k"], loop_thread()))
        return [f"idea:{symbol}"]
    monkeypatch.setattr(service_module, "simulate_equity", probe)

    def loop_thread() -> bool:
        try:
            asyncio.get_running_loop()
            return True
        except RuntimeError:
            return False

    created = asyncio.run(service._equity_sweep(names, tokens, NOW - timedelta(days=1), NOW, 1e18, {"k": 1}))
    assert created == len(names)
    assert [c[0] for c in calls] == names                          # the given order, chunk by chunk
    assert committed == [[f"idea:{s}" for s in names[:service_module.EQUITY_COMMIT_CHUNK]],
                         [f"idea:{s}" for s in names[service_module.EQUITY_COMMIT_CHUNK:]]]
    for symbol, daily, intraday, minutes, sessions, k, on_loop in calls:
        assert daily == [f"daily:{symbol}"] and intraday == [tokens[symbol]] and minutes == 15
        assert sessions == [NOW.date()] and k == 1
        assert on_loop is False                                     # never on the event loop's thread
    assert set(service._slow_seen) == set(names)


def test_the_own_levels_walk_runs_off_the_loop_thread(tmp_path, monkeypatch):
    from ideas.tests.test_t1491_own_stored_levels import APOLLO_DAY, _Pass, _bar, _option, _seed
    run = _Pass(tmp_path, monkeypatch, {777: [_bar(APOLLO_DAY, "11:00", 45, 46, 39, 41)]})
    first = _option()
    _seed(run, monkeypatch, first, _option(entry=30.0, stop=20.0), APOLLO_DAY)
    real, seen = service_module.own_levels.advance, []

    def probe(idea, bars, minutes, now, params, contexts, spot):
        try:
            asyncio.get_running_loop()
            seen.append("loop thread")
        except RuntimeError:
            seen.append("worker thread")
        return real(idea, bars, minutes, now, params, contexts, spot)
    monkeypatch.setattr(service_module.own_levels, "advance", probe)
    assert run.run()[0] == 1
    assert seen == ["worker thread"]
