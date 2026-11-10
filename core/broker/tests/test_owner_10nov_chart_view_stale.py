"""Owner 10 Nov 2026 (Slow pages: Charts view p95 505-539 ms, p50 78 ms): a chart part past its 5 s fresh window was
rebuilt while the read waited. Now a part still inside the bar it was built in is served at once while ONE background
build replaces it; a bar that closed since is built while the read waits, so a closed bar is never served late. Counted
builds, fixed clocks; no network. Fails on the old code (every read past the window waited for a build)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from src.services import chart_view as cv

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 11, 9, 10, 15, 1, tzinfo=IST).timestamp()   # just after a 15-minute bar opened
KEY = ("chart", "NIFTY", "", "15minute", "5D")


def test_a_stale_part_inside_its_bar_is_served_at_once_and_rebuilt_once_behind_it():
    async def scenario():
        store, mono, wall, built = cv._Store(), [0.0], [T0], []
        store.wall = lambda: wall[0]

        async def build():
            built.append(mono[0])
            return {"n": len(built)}
        clock = lambda: mono[0]   # noqa: E731
        assert await store.get(KEY, 5.0, build, clock) == ({"n": 1}, "built")
        mono[0] += 30.0
        wall[0] += 30.0
        first = await store.get(KEY, 5.0, build, clock)
        second = await store.get(KEY, 5.0, build, clock)
        assert first == second == ({"n": 1}, "stale")   # no read waited
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert len(built) == 2                           # one background build for both stale reads
        assert (await store.get(KEY, 5.0, build, clock))[0] == {"n": 2}
        return built
    asyncio.run(scenario())


def test_a_bar_that_closed_since_is_built_while_the_read_waits():
    async def scenario():
        store, mono, wall, built = cv._Store(), [0.0], [T0], []
        store.wall = lambda: wall[0]

        async def build():
            built.append(1)
            return {"n": len(built)}
        clock = lambda: mono[0]   # noqa: E731
        await store.get(KEY, 5.0, build, clock)
        mono[0] += 15 * 60.0
        wall[0] += 15 * 60.0                             # the 10:15 bar closed at 10:30
        assert await store.get(KEY, 5.0, build, clock) == ({"n": 2}, "extended")
    asyncio.run(scenario())


def test_the_bar_rule_follows_the_interval_and_spares_parts_without_bars():
    assert cv.same_bar(KEY, T0, T0 + 60) is True
    assert cv.same_bar(("chart", "NIFTY", "", "minute", "1D"), T0, T0 + 60) is False
    assert cv.same_bar(("alerts",), T0, T0 + 600) is True
