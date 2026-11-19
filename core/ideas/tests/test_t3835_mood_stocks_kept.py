"""T-3835 (perf capture 17-19 Nov 2026: GET /api/ideas/mood/stocks p50 377 ms, p95 897-1,109 ms against a 500 ms
budget, over budget for 17-19 minutes at a time).

Root cause: each stock mood is kept ``serve.cache_seconds`` (60 s) and the page polls every 60 s, so most reads found
every mood just expired and waited while all of them were built again (index list, news, breadth, quotes, compose),
behind the alert workers on the one event loop.

Now a kept stock mood past the window is served at once while ONE build replaces it behind the read, under the
every-index list's own rule (test_t4029_mood_indices_kept.py): the same IST day and session state, younger than the
minute parts' stale rule in session, and still saying what a compose would say now. Otherwise the read waits, as before.
Fixture inputs and a fixed clock; no network."""
from __future__ import annotations

import asyncio
from datetime import datetime

from ideas import clock as clk
from ideas.clock import IST
from ideas.tests.test_mood_service import MON_LIVE, service

AT_1020 = datetime(2026, 11, 16, 10, 20, tzinfo=IST)       # a Monday session, after the 10:15 read point
AT_1014 = datetime(2026, 11, 16, 10, 14, 30, tzinfo=IST)   # just before the 10:15 read point
ASKED = ["INFY", "TCS"]


async def _until(done, seconds: float = 5.0) -> None:
    """Wait (bounded) until ``done()``: the builds read their inputs on worker threads, so a loop turn is not enough."""
    async def poll():
        while not done():
            await asyncio.sleep(0.005)
    await asyncio.wait_for(poll(), seconds)


def _hold_quotes(svc):
    """Make the next stock build wait on ``gate`` (the stock quotes read every stock build makes)."""
    gate = asyncio.Event()
    calls = []
    real = svc.inputs.quotes

    async def slow(names):
        if set(names) <= set(ASKED):
            calls.append(list(names))
            await gate.wait()
        return await real(names)
    svc.inputs.quotes = slow
    return gate, calls


def test_a_read_after_the_cache_window_is_served_the_kept_stock_moods_without_waiting(tmp_path):
    """Old code: the read at 61 s waited for every asked stock to be built again (here: until the gate opens)."""
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT_1020)

    async def run():
        first = await svc.stocks(ASKED)
        clock.advance(61)
        gate, calls = _hold_quotes(svc)
        got = await asyncio.wait_for(svc.stocks(ASKED), 5)            # old code: waits for the gate (times out)
        assert all(a is b for a, b in zip(got, first))                # the kept moods, with their own build time
        await _until(lambda: calls)
        assert calls == [ASKED]                                       # one build started behind the read
        again = await asyncio.wait_for(svc.stocks(ASKED), 5)
        assert all(a is b for a, b in zip(again, first)) and calls == [ASKED]   # a second read starts no second build
        gate.set()
        await svc._stocks_refresh
        newer = await svc.stocks(ASKED)
        assert {m["built_at"] for m in newer} == {clock.now().isoformat()} != {m["built_at"] for m in first}
    with clk.use(clock):
        asyncio.run(run())


def test_inside_the_cache_window_nothing_is_built(tmp_path):
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT_1020)

    async def run():
        first = await svc.stocks(ASKED)
        clock.advance(30)
        _gate, calls = _hold_quotes(svc)
        assert await asyncio.wait_for(svc.stocks(ASKED), 1) == first
        return calls, svc._stocks_refresh
    with clk.use(clock):
        assert asyncio.run(run()) == ([], None)


def test_a_stock_asked_for_the_first_time_is_built_while_the_read_waits(tmp_path):
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT_1020)

    async def run():
        await svc.stocks(["TCS"])
        clock.advance(61)
        gate, calls = _hold_quotes(svc)
        read = asyncio.ensure_future(svc.stocks(ASKED))
        await _until(lambda: calls)
        assert not read.done() and calls[0] == ["INFY"]     # the new name is built now; TCS is rebuilt behind
        gate.set()
        assert [m["symbol"] for m in await read] == ASKED
    with clk.use(clock):
        asyncio.run(run())


def test_a_read_point_passing_or_an_old_mood_makes_the_read_wait(tmp_path):
    """The kept mood's record point (09:30) is no longer what a compose at 10:15:31 says; and a mood older than the
    minute parts' stale rule is never served."""
    for start, wait in ((AT_1014, 61.0), (AT_1020, None)):
        svc = service(tmp_path / str(start.minute), MON_LIVE)
        clock = clk.ManualClock(start)

        async def run():
            first = await svc.stocks(ASKED)
            clock.advance(wait or float(svc.cfg["freshness"]["minute_part_stale_seconds"]) + 1)
            gate, calls = _hold_quotes(svc)
            read = asyncio.ensure_future(svc.stocks(ASKED))
            await _until(lambda: calls)
            assert not read.done() and calls == [ASKED]
            gate.set()
            got = await read
            assert all(a is not b for a, b in zip(got, first))
        with clk.use(clock):
            asyncio.run(run())
