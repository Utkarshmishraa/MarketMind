"""T-1313: market-data's candle cache works for live reads, and every Kite request records which service asked.
(T-1520: the cache is now the day-piece cache, market_data/history_days.py.)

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
from market_data import api as api_mod
from market_data import history_days as hd
from market_data import kite as kite_mod
from market_data.chain import InsightData
from market_data.kite import CALLER, KiteClient, caller_tag
from market_data.options import IST
from market_data.snapshots import SnapshotStore

NOW = datetime(2026, 10, 22, 10, 22, 37, tzinfo=IST)
FROM = datetime(2026, 10, 22, 10, 15)
CLOSED_TO = datetime(2026, 10, 22, 10, 19, 59)       # the decisions BarCache 'to': inside the closed 10:15 5m bar
FORMING_TO = datetime(2026, 10, 22, 10, 22, 37)      # 'now': holds the forming 10:20 bar
CANDLES = [["2026-10-22T10:15:00+0530", 1, 2, 0.5, 1.5, 100]]


@pytest.fixture
def kite(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))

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
    client.candle_cache = hd.HistoryDays(None, now=lambda: NOW)          # memory only: no disk await in the race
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


def test_the_forming_bar_is_never_stored_and_only_it_is_asked_again(kite):
    """T-1520: the completed 10:15 bar of a window holding the forming 10:20 bar is kept; the next read of that window
    asks Kite only from 10:20 (the forming part), never the held bar again."""
    client, state = kite

    async def run():
        for to in (FORMING_TO, FORMING_TO, datetime(2026, 10, 22, 10, 20, 0)):
            await client.historical(1, "5minute", FROM, to, oi=False)
    asyncio.run(run())
    assert len(state["calls"]) == 3
    assert state["calls"][1]["from"] == "2026-10-22 10:20:00"          # only the forming part
    assert state["calls"][2] == {"from": "2026-10-22 10:15:00", "to": "2026-10-22 10:20:00", "oi": "0"}   # on-open: exact
    piece = client.candle_cache._pieces[("1", "5minute", 0, datetime(2026, 10, 22).date())]
    assert piece.hi == datetime(2026, 10, 22, 10, 19, 59)              # the forming 10:20 bar is not held


def test_window_alignment_follows_the_0915_grid():
    assert hd.last_bar_open("15minute", datetime(2026, 10, 22, 10, 14, 59)) == datetime(2026, 10, 22, 10, 0)
    assert hd.last_bar_open("60minute", datetime(2026, 10, 22, 11, 0)) == datetime(2026, 10, 22, 10, 15)
    assert hd.last_bar_open("day", datetime(2026, 10, 21, 15, 30)) == datetime(2026, 10, 21)
    assert hd.edges_are_clear("minute", datetime(2026, 10, 22, 9, 15), datetime(2026, 10, 22, 10, 21, 59))
    assert not hd.edges_are_clear("minute", datetime(2026, 10, 22, 9, 15), datetime(2026, 10, 22, 10, 21))  # on a bar open
    assert not hd.edges_are_clear("5minute", datetime(2026, 10, 22, 9, 16), datetime(2026, 10, 22, 10, 21, 59))
    assert hd.edges_are_clear("day", datetime(2026, 10, 1), datetime(2026, 10, 21, 23, 59, 59))
    assert not hd.edges_are_clear("day", datetime(2026, 10, 1, 9), datetime(2026, 10, 21, 23, 59))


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
    monkeypatch.setattr("shared.observability.client.configure", lambda _service: sink)
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    monkeypatch.setattr(api_mod, "read_session_credentials", lambda: (None, None))     # /health: no token check call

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
    # T-3872: answered calls are counted per caller and written when the window ends (here: at shutdown)
    callers = {f["caller"]: f["calls"] for e, f in sink.events
               if e == "kite_market_request_window" and f["endpoint_family"] == "historical"}
    assert callers == {"orchestrator": 1, "unknown": 1}
    assert not [e for e, _ in sink.events if e == "kite_market_request"]     # no row per answered call
    assert set(body["historical_cache"]["by_caller"]) == {"orchestrator", "unknown"}
