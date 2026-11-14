"""T-3465 (live 13 Nov 2026): 25 of 26 stock-option setups were missed as late; all were found in ONE lane pass at
10:03 IST ('seen 18 min after the 09:45 candle', 'seen 3 min after the 10:00 candle') with no warning logged.

Root cause: the lane reads each row's 1-minute bars as an URGENT history request with a 4 s budget
(option_lane.live.BARS_S), but RateLimiter.wait ignored the deadline of an urgent caller, so a lane run queued behind
every other urgent read (that morning's card and sweep reads) and LiveLane.start skipped every close while that one run
waited: nothing from 09:46 until the run came back at 10:03, then one late batch. The deadline now holds for urgent
callers too, and a row whose read did not finish in time is skipped this close with a warning (never judged on the bars
held before, never a silent wait). Real event loop, short simulated waits; no Kite."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

import pytest

from ideas import clock as clk
from ideas.ideas.option_lane import live, runner
from ideas.ideas.pacing import LimiterDeadline, RateLimiter
from shared.session import IST


def test_an_urgent_read_with_a_deadline_never_queues_behind_a_long_urgent_line():
    # T-3617: it no longer gives up behind the line either: it takes the next free slot ahead of it
    async def main():
        limiter = RateLimiter(1000.0)
        await limiter.lock.acquire()          # the line ahead: urgent reads holding the limiter for minutes
        began = clk.monotonic()
        try:
            await asyncio.wait_for(limiter.wait(urgent=True, deadline=clk.monotonic() + 0.05), 2.0)
        except LimiterDeadline:
            return "gave up", limiter.granted
        except asyncio.TimeoutError:          # old code: still waiting for the lock long past its 0.05 s budget
            return None, limiter.granted
        finally:
            limiter.lock.release()
        return clk.monotonic() - began, limiter.granted
    waited, granted = asyncio.run(main())
    assert isinstance(waited, float) and waited < 1.0 and granted == 1


def test_an_urgent_read_without_a_deadline_and_one_in_time_are_granted_as_before():
    async def main():
        limiter = RateLimiter(1000.0)
        await limiter.wait(urgent=True)
        await limiter.wait(urgent=True, deadline=clk.monotonic() + 1.0)
        return limiter.granted
    assert asyncio.run(main()) == 2


class _Service:
    def __init__(self, done: bool):
        self.done = done
        self.clock = lambda: datetime(2026, 11, 13, 9, 46, 5, tzinfo=IST)
        self.cache = self

    async def _prefetch(self, requests, now, urgent, deadline):
        assert urgent is True and deadline is not None
        return [self.done] * len(requests)

    def bars(self, token, interval, since):
        return ["held"]


def test_a_lane_row_whose_read_missed_its_budget_is_skipped_with_a_warning(caplog):
    since = datetime(2026, 11, 13, 9, 15, tzinfo=IST)
    late, ok = live.LiveLane(_Service(False)), live.LiveLane(_Service(True))
    assert asyncio.run(ok.bars(1, "1m", since)) == ["held"]
    with pytest.raises(live.BarsLate):
        asyncio.run(late.bars(1, "1m", since))
    deps = type("Deps", (), {"bars": staticmethod(late.bars)})()
    with caplog.at_level(logging.WARNING):
        got = asyncio.run(runner._bars_of(deps, [1, 2], since - timedelta(minutes=0)))
    assert got == {} and "option_lane_bars_unreadable" in caplog.text and "BarsLate" in caplog.text
