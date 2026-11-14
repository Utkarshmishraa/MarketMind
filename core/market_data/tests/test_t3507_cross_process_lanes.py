"""T-3507 (review 13 Nov 2026): Kite priority lanes held only inside one process (kite_limiter.LaneGate in market-data).
Between processes the shared slot was first come, first served: a waiter held the family's flock while it slept for its
slot, so a bulk burst in one service (jobs' band fetch, a backtest fetch, the broker's own reads) kept the slot file
locked and an urgent quote from another process waited behind it at 09:15.

Now every waiting caller lists its lane and ask time in the family's shared ``<budget>.waiters`` file and the slot goes
to the first by (lane, ask time) across processes; the spacing is unchanged. The "other process" is a second thread with
its own open file (flock locks belong to the open file, so it contends exactly as another process does), on a fixed
clock that moves only when a caller sleeps; no network, no real waiting. The spacing under two real processes is
test_t413_kite_limiter_shared. Fails on the code before T-3507 (the bulk caller, holding the lock while it slept, took
the slot first; there was no lane at the shared slot).
"""
from __future__ import annotations

import json
import threading

import pytest

import kite_limiter


@pytest.fixture
def limiter_dir(tmp_path, monkeypatch):
    for name in ("KITE_LIMITER_DIR", "KITE_LIMIT_QUOTE_PER_SECOND", "KITE_LIMIT_HISTORICAL_PER_SECOND",
                 "KITE_LIMIT_OTHER_PER_SECOND"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path))
    return tmp_path


class Clock:
    """One fixed clock for both callers; it moves only when one of them sleeps."""

    def __init__(self, at: float = 1000.0):
        self.at = at

    def now(self) -> float:
        return self.at

    def sleep(self, seconds: float) -> None:
        self.at += seconds


def test_an_urgent_caller_of_another_process_takes_the_next_slot_ahead_of_a_bulk_burst(limiter_dir):
    clock, order, grants = Clock(), [], {}
    step = kite_limiter.interval("quote")
    kite_limiter.acquire_sync("quote", clock.now, clock.sleep, lane="bulk")          # the burst's first call: at once

    def urgent():   # another service's open-position quote, asked while the burst waits for its next slot
        grants["urgent"] = kite_limiter.acquire_sync("quote", clock.now, clock.sleep, lane="urgent")
        order.append("urgent")

    started = []

    def bulk_sleep(seconds):
        if not started:
            started.append(threading.Thread(target=urgent, daemon=True))
            started[0].start()
            started[0].join(2.0)     # old code: blocked on the lock the sleeping bulk caller held
        clock.sleep(seconds)
    grants["bulk"] = kite_limiter.acquire_sync("quote", clock.now, bulk_sleep, lane="bulk")
    order.append("bulk")
    started[0].join(5.0)
    assert order == ["urgent", "bulk"]                                   # the urgent read went first
    assert grants["bulk"] - grants["urgent"] >= step - 1e-9              # and the spacing held
    assert json.loads((limiter_dir / "quote.waiters").read_text()) == {}  # nobody left listed


def test_within_one_lane_the_earlier_ask_goes_first_whichever_process(limiter_dir):
    clock, order = Clock(), []
    kite_limiter.acquire_sync("quote", clock.now, clock.sleep)
    first_sleep, yielded, served = [], threading.Event(), threading.Event()

    def later_sleep(seconds):
        if seconds == kite_limiter.YIELD_S:   # the slot is free, but the earlier caller is listed: it is left to it
            yielded.set()
            served.wait(5.0)
        clock.sleep(seconds)

    def later():
        kite_limiter.acquire_sync("quote", clock.now, later_sleep, lane="normal")
        order.append("later")

    def sleep(seconds):
        if not first_sleep:
            clock.at += 0.001            # the other process asks a moment later
            first_sleep.append(threading.Thread(target=later, daemon=True))
            first_sleep[0].start()
            yielded.wait(2.0)            # the later caller reached the free slot first in time, and yielded
        clock.sleep(seconds)
    kite_limiter.acquire_sync("quote", clock.now, sleep, lane="normal")
    order.append("earlier")
    served.set()
    first_sleep[0].join(5.0)
    assert yielded.is_set() and order == ["earlier", "later"]


def test_a_dead_waiters_row_holds_nobody_back(limiter_dir):
    clock = Clock()
    stale = clock.at - kite_limiter.WAITER_STALE_S - 1
    (limiter_dir / "quote.waiters").write_text(json.dumps({"gone": [0, stale, stale]}))   # urgent, its look long past
    slept = []
    granted = kite_limiter.acquire_sync("quote", clock.now, slept.append, lane="bulk")
    assert granted == clock.at and slept == []                          # the free slot went at once


def test_a_refused_waiter_leaves_the_list_and_spends_no_slot(limiter_dir):
    clock = Clock()
    kite_limiter.acquire_sync("quote", clock.now, clock.sleep)
    path = limiter_dir / "quote.next"

    def sleep(seconds):          # while it waits, a 429 in another process rests the key for 60 s
        path.write_text(repr(clock.at + 60))
        clock.sleep(seconds)
    with kite_limiter.wait_limit(5.0):
        with pytest.raises(kite_limiter.KiteQueueTimeout):
            kite_limiter.acquire_sync("quote", clock.now, sleep, lane="urgent")
    assert json.loads((limiter_dir / "quote.waiters").read_text()) == {}
    assert float(path.read_text()) > clock.at + 2                       # the rest stands; no grant was written


def test_in_lane_reaches_the_worker_thread_of_an_async_acquire(monkeypatch):
    import asyncio
    seen = []
    monkeypatch.setattr(kite_limiter, "acquire_sync",
                        lambda family, now, sleep, account, *, abandoned: seen.append(kite_limiter._LANE.get()))

    async def scenario():
        with kite_limiter.in_lane("urgent"):
            await kite_limiter.acquire("quote")
        await kite_limiter.acquire("quote")
    asyncio.run(scenario())
    assert seen == ["urgent", None]
