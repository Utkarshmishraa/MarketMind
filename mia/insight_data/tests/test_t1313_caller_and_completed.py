"""T-1313: market-data's candle cache works for live reads, and every Kite request records which service asked.

Old: a 'to' inside a bar was assumed to be a bar open, so a window ending inside the last closed bar never settled;
two in-bar 'to' values were separate keys; no caller was recorded. SIMULATED Kite only (httpx MockTransport, fixed
clock, no network, no sleeps).
"""
from __future__ import annotations

import asyncio
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient

import kite_limiter
from insight_data import api as api_mod
from insight_data import candle_cache as cc
from insight_data import kite as kite_mod
from insight_data.chain import InsightData
from insight_data.kite import CALLER, KiteClient, caller_tag
from insight_data.options import IST
from insight_data.snapshots import SnapshotStore

NOW = datetime(2026, 10, 22, 10, 22, 37, tzinfo=IST)
FROM = datetime(2026, 10, 22, 10, 15)
CLOSED_TO = datetime(2026, 10, 22, 10, 19, 59)       # the decisions BarCache 'to': inside the closed 10:15 5m bar
FORMING_TO = datetime(2026, 10, 22, 10, 22, 37)      # 'now': holds the forming 10:20 bar
CANDLES = [["2026-10-22T10:15:00+0530", 1, 2, 0.5, 1.5, 100]]


@pytest.fixture
def kite(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    monkeypatch.setattr(kite_mod, "MIN_INTERVAL", 0.0)

    async def acquire(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    state = {"calls": [], "gate": None}

    async def handler(request: httpx.Request):
        state["calls"].append(dict(request.url.params))
        if state["gate"] is not None:
            await state["gate"].wait()
        return httpx.Response(200, json={"status": "success", "data": {"candles": CANDLES}})

    client = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client.candle_cache = cc.CandleCache(now=lambda: NOW)
    return client, state


async def _as(caller: str, coro):
    CALLER.set(caller)
    return await coro


def test_two_callers_asking_the_same_completed_window_make_one_kite_call(kite):
    client, state = kite
    events = []
    client.request_observer = lambda **fields: events.append(fields)

    async def run():
        state["gate"] = asyncio.Event()
        reads = [asyncio.ensure_future(_as(name, client.historical(1, "5minute", FROM, CLOSED_TO, oi=False)))
                 for name in ("orchestrator", "server-chart")]
        await asyncio.sleep(0)
        state["gate"].set()
        both = await asyncio.gather(*reads)
        state["gate"] = None
        later = await _as("signal-engine", client.historical(1, "5minute", FROM, CLOSED_TO, oi=False))
        return both, later

    (first, second), later = asyncio.run(run())
    assert first == second == later == CANDLES
    assert len(state["calls"]) == 1                                      # coalesced, then served from the cache
    stats = client.candle_cache.stats()
    assert stats["stored"] == 1 and stats["hits"] == 1 and stats["coalesced"] == 1
    assert stats["by_caller"]["orchestrator"]["upstream_calls"] == 1
    assert stats["by_caller"]["server-chart"]["coalesced"] == 1
    assert stats["by_caller"]["signal-engine"]["hits"] == 1
    assert [e["caller"] for e in events] == ["orchestrator"] and events[0]["family"] == "historical"


def test_a_completed_window_ending_inside_its_last_bar_is_cached(kite):
    """Old: 10:19:59 + 5 min + grace > 10:22:37 -> 'not cacheable' (it assumed a bar could open at 10:19:59)."""
    client, state = kite

    async def run():
        for _ in range(3):
            await client.historical(1, "5minute", FROM, CLOSED_TO, oi=False)
    asyncio.run(run())
    assert len(state["calls"]) == 1 and client.candle_cache.stats()["hits"] == 2


def test_two_to_values_inside_the_same_bar_share_one_key(kite):
    client, state = kite

    async def run():
        await client.historical(1, "5minute", FROM, CLOSED_TO, oi=False)
        await client.historical(1, "5minute", FROM, datetime(2026, 10, 22, 10, 17, 30), oi=False)
        await client.historical(1, "5minute", FROM, datetime(2026, 10, 22, 10, 20), oi=False)   # on a bar open: own key
    asyncio.run(run())
    assert len(state["calls"]) == 2
    assert state["calls"][0]["to"] == "2026-10-22 10:19:59"            # Kite is still sent the caller's own 'to'


def test_a_window_that_can_hold_the_forming_bar_is_never_cached(kite):
    client, state = kite

    async def run():
        for to in (FORMING_TO, FORMING_TO, datetime(2026, 10, 22, 10, 20, 0)):
            await client.historical(1, "5minute", FROM, to, oi=False)
    asyncio.run(run())
    stats = client.candle_cache.stats()
    assert len(state["calls"]) == 3 and stats["entries"] == 0 and stats["not_cacheable"] == 3


def test_window_alignment_follows_the_0915_grid():
    assert cc.last_bar_open("15minute", datetime(2026, 10, 22, 10, 14, 59)) == datetime(2026, 10, 22, 10, 0)
    assert cc.last_bar_open("60minute", datetime(2026, 10, 22, 11, 0)) == datetime(2026, 10, 22, 10, 15)
    assert cc.last_bar_open("day", datetime(2026, 10, 21, 15, 30)) == datetime(2026, 10, 21)
    assert cc.window_key("minute", datetime(2026, 10, 22, 10, 21, 59)) == "in-bar 2026-10-22 10:21:00"
    assert cc.window_key("minute", datetime(2026, 10, 22, 10, 21)) == "2026-10-22 10:21:00"
    assert cc.MAX_ENTRIES >= 2048 and cc.MAX_CANDLES == 100_000         # more small windows, same memory bound


def test_caller_tags_are_sanitised():
    assert caller_tag("Orchestrator") == "orchestrator"
    assert caller_tag(None) == "unknown" and caller_tag("") == "unknown"
    assert caller_tag("bad tag; drop") == "unknown" and caller_tag("x" * 41) == "unknown"


def test_the_caller_header_reaches_the_kite_market_request_event(tmp_path, monkeypatch):
    class Sink:
        dropped = 0

        def __init__(self):
            self.events = []

        def emit(self, event, **fields):
            self.events.append((event, fields))

    sink = Sink()
    monkeypatch.setattr("market_observability.client.configure", lambda _service: sink)
    monkeypatch.setattr(kite_mod, "credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    monkeypatch.setattr(api_mod, "credentials", lambda: (None, None))     # /health: no token check call
    monkeypatch.setattr(kite_mod, "MIN_INTERVAL", 0.0)

    async def acquire(_family):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)

    def handler(_request):
        return httpx.Response(200, json={"status": "success", "data": {"candles": CANDLES}})

    kite = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    app = api_mod.create_app(data=InsightData(kite), store=SnapshotStore(tmp_path / "s.db"), record=False)
    with TestClient(app) as http:
        params = {"from": "2026-10-20 09:15:00", "to": "2026-10-20 15:29:59"}
        assert http.get("/api/market/historical/1/minute", params=params,
                        headers={"X-MarketMind-Caller": "orchestrator"}).status_code == 200
        assert http.get("/api/market/historical/2/minute", params=params).status_code == 200
        body = http.get("/health").json()
    callers = [f["caller"] for e, f in sink.events if e == "kite_market_request" and f["endpoint_family"] == "historical"]
    assert callers == ["orchestrator", "unknown"]
    assert set(body["historical_cache"]["by_caller"]) == {"orchestrator", "unknown"}
