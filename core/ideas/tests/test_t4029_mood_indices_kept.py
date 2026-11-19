"""T-4029 (owner 17 Nov 14:12, market in session: "idea page loading too slow"; Logs: GET /api/ideas/mood/indices
answers in 1.0-1.6 s against a 500 ms budget, ~22 browser reads per 15 min). Root cause: every index mood is cached
``serve.cache_seconds`` (60 s) and the browser re-reads about every 40 s, so most reads found the cache expired and
waited while every index was built again, one after another (option context, index list, news, breadth, compose),
behind the alert workers on the one event loop.

Now a read after the cache window is served the kept every-index list at once while ONE build replaces it behind the
read, but only while that list still says exactly what a compose of its parts would say now (stale flags, read labels,
the time label, the record point), on the same IST day and session state, and younger than the minute parts' stale
rule. Otherwise the read waits, as before. Fixture inputs and a fixed clock; no network."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

from ideas import clock as clk
from ideas.clock import IST
from ideas.tests.test_mood_service import FRI_CLOSE, MON_LIVE, service

AT_1020 = datetime(2026, 11, 16, 10, 20, tzinfo=IST)   # a Monday session, after the 10:15 read point
AT_1014 = datetime(2026, 11, 16, 10, 14, 30, tzinfo=IST)   # just before the 10:15 read point


def _hold_index_list(svc):
    """Make the next build wait on ``gate`` (the index list read every build makes once its 60 s cache expired)."""
    gate = asyncio.Event()
    calls = []
    real = svc.inputs.indices

    async def slow():
        calls.append(clk.now())
        await gate.wait()
        return await real()
    svc.inputs.indices = slow
    return gate, calls


async def _yield(n=20):
    for _ in range(n):
        await asyncio.sleep(0)


def test_read_after_the_cache_window_is_served_the_kept_list_without_waiting(tmp_path):
    """Old code: the read at 61 s waited for the whole rebuild (here: forever, until the gate opens)."""
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT_1020)

    async def run():
        first = await svc.all_indices()
        clock.advance(61)
        gate, calls = _hold_index_list(svc)
        read = asyncio.ensure_future(svc.all_indices())
        await _yield()
        assert read.done(), "the read waited for the rebuild"
        assert read.result() is first                      # the kept list, unchanged, with its own build time
        assert len(calls) == 1                             # one build started behind the read
        again = await asyncio.wait_for(svc.all_indices(), 1)
        assert again is first and len(calls) == 1         # a second read joins nothing new: still one build
        gate.set()
        await svc._index_list.rebuilding["all"]
        newer = await svc.all_indices()
        assert newer is not first
        assert {m["built_at"] for m in newer} == {clock.now().isoformat()} != {m["built_at"] for m in first}
        return svc._index_list.stats
    with clk.use(clock):
        stats = asyncio.run(run())
    assert stats["stale"] == 2 and stats["built"] == 1


def test_inside_the_cache_window_nothing_is_built(tmp_path):
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT_1020)

    async def run():
        first = await svc.all_indices()
        clock.advance(30)
        _gate, calls = _hold_index_list(svc)
        assert await asyncio.wait_for(svc.all_indices(), 1) == first   # as before: the cached moods
        return calls
    with clk.use(clock):
        assert asyncio.run(run()) == []


def test_a_read_point_passing_makes_the_read_wait_for_the_new_list(tmp_path):
    """The kept list's record point (09:30) is no longer what a compose at 10:15:31 says (10:15): never served."""
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT_1014)

    async def run():
        first = await svc.all_indices()
        clock.advance(61)
        gate, _calls = _hold_index_list(svc)
        read = asyncio.ensure_future(svc.all_indices())
        await _yield()
        assert not read.done()
        gate.set()
        got = await read
        assert got is not first and got[0]["record"]["point"] == "10:15" != first[0]["record"]["point"]
    with clk.use(clock):
        asyncio.run(run())


def test_a_part_flag_that_changed_makes_the_read_wait(tmp_path):
    """_still_current re-derives each part's stale flag: a kept mood whose flag differs from now's is never served."""
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT_1020)

    async def run():
        first = await svc.all_indices()
        assert svc._still_current(first[0], clock.now())
        first[0]["parts"][0]["stale"] = not first[0]["parts"][0]["stale"]
        assert not svc._still_current(first[0], clock.now())
        clock.advance(61)
        gate, _calls = _hold_index_list(svc)
        read = asyncio.ensure_future(svc.all_indices())
        await _yield()
        assert not read.done()
        gate.set()
        assert await read is not first
    with clk.use(clock):
        asyncio.run(run())


def test_older_than_the_minute_parts_stale_rule_waits(tmp_path):
    svc = service(tmp_path, MON_LIVE)
    clock = clk.ManualClock(AT_1020)

    async def run():
        first = await svc.all_indices()
        clock.advance(float(svc.cfg["freshness"]["minute_part_stale_seconds"]) + 1)
        gate, _calls = _hold_index_list(svc)
        read = asyncio.ensure_future(svc.all_indices())
        await _yield()
        assert not read.done()
        gate.set()
        assert await read is not first
    with clk.use(clock):
        asyncio.run(run())


SAT_1100 = datetime(2026, 11, 14, 11, 0, tzinfo=IST)   # a Saturday: off-market all day


def test_off_market_a_read_after_the_closed_cache_window_does_not_wait(tmp_path):
    """T-3795 / T-3810 (perf capture 17-19 Nov 2026: off-market the page polls every 60 s and the list is kept
    serve.closed_cache_seconds, so every 15 min one read waited 1.6-6 s for every index to be built again from data
    that cannot change before the next pre-open). Old code: this read waited for the whole rebuild."""
    svc = service(tmp_path, FRI_CLOSE)
    clock = clk.ManualClock(SAT_1100)

    async def run():
        first = await svc.all_indices()
        assert first[0]["market_closed"] is True
        clock.advance(float(svc.cfg["serve"]["closed_cache_seconds"]) + 61)   # the first page poll after the window
        gate, calls = _hold_index_list(svc)
        read = asyncio.ensure_future(svc.all_indices())
        await _yield()
        assert read.done(), "the off-market read waited for the rebuild"
        assert read.result() is first and len(calls) == 1      # the kept list at once, one build behind it
        clock.advance(60)                                      # the next page poll, that build still held: no second one
        assert await asyncio.wait_for(svc.all_indices(), 1) is first and len(calls) == 1
        gate.set()
        await svc._index_list.rebuilding["all"]
        newer = await svc.all_indices()
        assert newer is not first                              # the page's next poll shows the rebuilt list
        assert {m["built_at"] for m in newer}.isdisjoint({m["built_at"] for m in first})
        return svc._index_list.stats
    with clk.use(clock):
        stats = asyncio.run(run())
    assert stats["built"] == 1 and stats["stale"] == 2


def test_off_market_a_new_day_still_waits_for_its_own_list(tmp_path):
    """The kept list never crosses midnight: Sunday's first read builds Sunday's list (the hard version)."""
    svc = service(tmp_path, FRI_CLOSE)
    clock = clk.ManualClock(SAT_1100)

    async def run():
        first = await svc.all_indices()
        clock.advance(14 * 3600)                               # Sunday 01:00
        gate, _calls = _hold_index_list(svc)
        read = asyncio.ensure_future(svc.all_indices())
        await _yield()
        assert not read.done()
        gate.set()
        assert await read is not first
    with clk.use(clock):
        asyncio.run(run())


def test_the_list_is_the_same_as_building_every_index_in_turn(tmp_path):
    """Results identical: the served list equals the old one-after-another build on the same inputs and instant."""
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    new, old = service(tmp_path / "a", MON_LIVE), service(tmp_path / "b", MON_LIVE)
    with clk.use(clk.ManualClock(AT_1020)):
        served = asyncio.run(new.all_indices())
        built = asyncio.run(old._build_all_indices())
    assert json.dumps(served, sort_keys=True, default=str) == json.dumps(built, sort_keys=True, default=str)
