"""T-1173: completed-candle cache with single flight for Kite historical reads. SIMULATED Kite only (httpx
MockTransport, fixed clock, no network, no sleeps). Old code: no cache, so every read below made its own Kite call."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

import kite_limiter
from insight_data import api as api_mod
from insight_data import candle_cache as cc
from insight_data import kite as kite_mod
from insight_data.chain import InsightData
from insight_data.kite import KiteClient, KiteError
from insight_data.options import IST
from insight_data.snapshots import SnapshotStore

NOW = datetime(2026, 10, 15, 11, 0, 0, tzinfo=IST)
PAST = (datetime(2026, 10, 14, 9, 15), datetime(2026, 10, 14, 15, 30))        # yesterday: every bar completed
FORMING = (datetime(2026, 10, 15, 9, 15), datetime(2026, 10, 15, 11, 0))      # to = now: holds the forming bar
TODAY_DONE = (datetime(2026, 10, 15, 9, 15), datetime(2026, 10, 15, 10, 0))   # today, bars all closed
CANDLES = [["2026-10-14T09:15:00+0530", 1, 2, 0.5, 1.5, 100, 7], ["2026-10-14T09:20:00+0530", 1.5, 2, 1, 1.8, 90, 8]]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def kite(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    monkeypatch.setattr(kite_mod, "MIN_INTERVAL", 0.0)
    acquired: list[str] = []

    async def acquire(family):
        acquired.append(family)
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    state = {"calls": 0, "gate": None, "status": 200}

    async def handler(request: httpx.Request):
        state["calls"] += 1
        if state["gate"] is not None:
            await state["gate"].wait()
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"status": "error"})
        return httpx.Response(200, json={"status": "success", "data": {"candles": CANDLES}})

    client = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    clock = Clock()
    client.candle_cache = cc.CandleCache(clock=clock, now=lambda: NOW)
    return client, state, clock, acquired


def test_two_concurrent_identical_requests_make_one_kite_call(kite):
    client, state, _, acquired = kite

    async def run():
        state["gate"] = asyncio.Event()
        reads = [asyncio.ensure_future(client.historical(256265, "5minute", *PAST)) for _ in range(2)]
        await asyncio.sleep(0)
        state["gate"].set()
        return await asyncio.gather(*reads)

    first, second = asyncio.run(run())
    assert first == second == CANDLES
    assert state["calls"] == 1 and acquired == ["historical"]          # the rate limiter is asked once, not twice
    stats = client.candle_cache.stats()
    assert stats["upstream_calls"] == 1 and stats["coalesced"] == 1 and stats["misses"] == 2


def test_a_completed_window_is_served_from_the_cache_and_keyed_by_what_kite_is_sent(kite):
    client, state, _, _ = kite

    async def run():
        await client.historical(256265, "5minute", *PAST)
        await client.historical("256265", "5minute", *PAST)            # same window, token as text: same key
        await client.historical(256265, "5minute", *PAST, oi=False)    # different request: its own Kite call
    asyncio.run(run())
    assert state["calls"] == 2 and client.candle_cache.stats()["hits"] == 1


def test_a_window_that_can_hold_the_forming_bar_is_never_cached(kite):
    client, state, _, _ = kite

    async def run():
        await client.historical(256265, "5minute", *FORMING)
        await client.historical(256265, "5minute", *FORMING)
        await client.historical(256265, "day", datetime(2026, 10, 1), datetime(2026, 10, 15, 15, 30))  # today's day bar
    asyncio.run(run())
    stats = client.candle_cache.stats()
    assert state["calls"] == 3 and stats["hits"] == 0 and stats["entries"] == 0 and stats["not_cacheable"] == 3


def test_concurrent_reads_of_a_forming_window_still_share_one_call(kite):
    client, state, _, _ = kite

    async def run():
        state["gate"] = asyncio.Event()
        reads = [asyncio.ensure_future(client.historical(256265, "minute", *FORMING)) for _ in range(3)]
        await asyncio.sleep(0)
        state["gate"].set()
        return await asyncio.gather(*reads)

    asyncio.run(run())
    assert state["calls"] == 1 and client.candle_cache.stats()["entries"] == 0


def test_an_error_is_never_cached_and_every_waiter_sees_it(kite):
    client, state, _, _ = kite
    state["status"] = 500

    async def run():
        state["gate"] = asyncio.Event()
        reads = [asyncio.ensure_future(client.historical(256265, "5minute", *PAST)) for _ in range(2)]
        await asyncio.sleep(0)
        state["gate"].set()
        results = await asyncio.gather(*reads, return_exceptions=True)
        state["gate"], state["status"] = None, 200
        return results, await client.historical(256265, "5minute", *PAST)

    results, after = asyncio.run(run())
    assert all(isinstance(r, KiteError) for r in results)
    assert after == CANDLES and state["calls"] == 2                     # the failure was not remembered
    assert client.candle_cache.stats()["upstream_errors"] == 1


def test_a_settled_window_that_touches_today_expires_after_the_ttl(kite):
    client, state, clock, _ = kite

    async def run():
        await client.historical(256265, "5minute", *TODAY_DONE)
        await client.historical(256265, "5minute", *TODAY_DONE)
        clock.t += cc.TODAY_TTL_SECONDS
        await client.historical(256265, "5minute", *TODAY_DONE)
        await client.historical(256265, "5minute", *PAST)
        clock.t += 10 * cc.TODAY_TTL_SECONDS                            # a window wholly before today never expires
        await client.historical(256265, "5minute", *PAST)
    asyncio.run(run())
    assert state["calls"] == 3


def test_a_caller_that_goes_away_does_not_cancel_the_shared_call(kite):
    client, state, _, _ = kite

    async def run():
        state["gate"] = asyncio.Event()
        leader = asyncio.ensure_future(client.historical(256265, "5minute", *PAST))
        follower = asyncio.ensure_future(client.historical(256265, "5minute", *PAST))
        await asyncio.sleep(0)
        leader.cancel()
        state["gate"].set()
        return await follower

    assert asyncio.run(run()) == CANDLES and state["calls"] == 1


def test_the_cache_is_bounded_least_recently_used_first():
    cache = cc.CandleCache(max_entries=2, clock=Clock(), now=lambda: NOW)

    async def run():
        async def fetch():
            return CANDLES
        for day in (10, 11, 12, 10):
            await cache.get(("1", "day", f"2026-10-{day}", "x", 1), "day", datetime(2026, 10, day), fetch)
    asyncio.run(run())
    stats = cache.stats()
    assert stats["entries"] == 2 and stats["evicted"] == 2 and stats["upstream_calls"] == 4
    assert cache.max_entries == 2 and cc.MAX_ENTRIES > 0 and cc.MAX_CANDLES > 0


def test_cache_policy_never_stores_a_window_inside_the_current_bar():
    now = NOW.replace(tzinfo=None)                                       # 11:00:00, the 11:00 5m bar is forming
    # T-1313: the last bar a window can hold opens at 'to' aligned down to the 09:15 grid (Kite stamps bar opens)
    grace = timedelta(seconds=cc.COMPLETE_GRACE_SECONDS)
    second = timedelta(seconds=1)
    assert cc.cache_policy("5minute", now, NOW) is False                          # can hold the forming 11:00 bar
    assert cc.cache_policy("5minute", now - second, NOW) is False                 # 10:55 bar closed, inside the grace
    assert cc.cache_policy("5minute", now - second, NOW + grace - second) is False
    assert cc.cache_policy("5minute", now - second, NOW + grace) == cc.TODAY_TTL_SECONDS
    assert cc.cache_policy("5minute", now - timedelta(minutes=5, seconds=1), NOW) == cc.TODAY_TTL_SECONDS  # 10:50 bar
    assert cc.cache_policy("day", now - timedelta(days=1), NOW) is None
    assert cc.cache_policy("week", now - timedelta(days=9), NOW) is False


def test_health_reports_the_historical_cache_counters(tmp_path, monkeypatch):
    monkeypatch.setattr(api_mod, "credentials", lambda: (None, None))
    client = TestClient(api_mod.create_app(data=InsightData(KiteClient(tmp_path)), store=SnapshotStore(tmp_path / "s.db"),
                                           record=False))
    body = client.get("/health").json()
    assert {"hits", "misses", "coalesced", "upstream_calls", "upstream_errors", "entries"} <= set(body["historical_cache"])
