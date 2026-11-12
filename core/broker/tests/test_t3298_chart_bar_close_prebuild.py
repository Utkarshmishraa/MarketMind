"""T-3298 (in-app timing 11 Nov 10:44: /zerodha/chart/view 532 ms; 24 h p95 537 ms, p50 86 ms): a part built in an
earlier bar is never served, so the first read after every bar close waited for a whole build. Now a chart part that is
read is built again just after its bar closes, while prices can move. Counting test: builds a read waited for. Pinned
clocks; the bar-close timer is fired by hand; no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from src.services import chart_view as cv

IST = timezone(timedelta(hours=5, minutes=30))
BEFORE_CLOSE = datetime(2026, 11, 12, 10, 14, 59, 500000, tzinfo=IST).timestamp()   # half a second before 10:15
KEY = ("chart", "NIFTY", "", "minute", "1D")


def _store(prices_move=True):
    store, mono, wall, built = cv._Store(), [0.0], [BEFORE_CLOSE], []
    store.wall = lambda: wall[0]
    store.prices_move = lambda: prices_move

    async def build():
        built.append(wall[0])
        return {"n": len(built)}
    return store, mono, wall, built, build, (lambda: mono[0])


def test_the_read_after_a_bar_close_finds_the_new_bars_part_without_waiting():
    async def scenario():
        store, mono, wall, built, build, clock = _store()
        assert await store.get(KEY, 5.0, build, clock) == ({"n": 1}, "built")
        timer = store.timers[KEY]
        due = timer.when() - asyncio.get_running_loop().time()
        assert 0.4 < due <= 0.5 + cv.BAR_SETTLE_S + 0.01      # just after the 10:15 close
        mono[0] += 0.5 + cv.BAR_SETTLE_S
        wall[0] += 0.5 + cv.BAR_SETTLE_S                      # 10:15:02, the new bar
        fire = timer._callback
        timer.cancel()
        fire()                                                # the timer fires
        await asyncio.gather(*store.behind.values())
        assert len(built) == 2                                # built ahead of the reads
        waited_before = len(built)
        assert await store.get(KEY, 5.0, build, clock) == ({"n": 2}, "memory")   # old code: this read waited ("extended")
        assert len(built) == waited_before
        assert KEY in store.timers                            # the next close is armed too
        store.clear()
    asyncio.run(scenario())


def test_a_part_nobody_reads_any_more_is_not_prebuilt():
    async def scenario():
        store, mono, wall, built, build, clock = _store()
        await store.get(KEY, 5.0, build, clock)
        mono[0] += cv.PREBUILD_READ_WITHIN_S
        store.timers[KEY]._callback()
        assert store.behind == {} and len(built) == 1
        store.clear()
    asyncio.run(scenario())


def test_no_prebuild_while_prices_cannot_move():
    async def scenario():
        store, _mono, _wall, _built, build, clock = _store(prices_move=False)
        await store.get(KEY, 5.0, build, clock)
        assert store.timers == {}
        await store.get(("chart", "NIFTY", "", "day", "1Y"), 5.0, build, clock)
        assert store.timers == {}
    asyncio.run(scenario())


def test_seconds_to_the_bar_close_follow_the_interval():
    assert abs(cv.seconds_to_bar_close(KEY, BEFORE_CLOSE) - 0.5) < 1e-6
    assert abs(cv.seconds_to_bar_close(("chart", "NIFTY", "", "15minute", "5D"), BEFORE_CLOSE) - 0.5) < 1e-6
    assert cv.seconds_to_bar_close(("chart", "NIFTY", "", "day", "1Y"), BEFORE_CLOSE) is None
    assert cv.seconds_to_bar_close(("alerts",), BEFORE_CLOSE) is None
