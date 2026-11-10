"""T-1976 (architecture review 26 Oct, B section 5 P2 and A-12): the per-caller upstream call record.

Before, market-data counted Kite calls per caller (kite_market_request) and cache hits per caller in aggregate
(/health historical_cache), but no row said, for one read, who asked what, whether the cache met it, how long it
waited for a Kite slot and how old the data it served was; so a 3.6 s History read could not be traced to its queue
wait or to a miss. Now every Kite-backed read (historical, quotes) emits one ``market_data_upstream`` record: caller,
key, outcome (hit / coalesced / miss; quotes also joined / partial), queue_wait_ms, data_age_s, duration_ms. These
tests fail on the old code (no record). SIMULATED Kite (httpx MockTransport), fixed clocks, no network."""
from __future__ import annotations

import asyncio
from datetime import datetime

import httpx
import pytest

import kite_limiter
from market_data import history_days as hd
from market_data import kite as kite_mod
from market_data.kite import CALLER, KiteClient
from market_data.options import IST

NOW = datetime(2026, 10, 22, 10, 22, 37, tzinfo=IST)
FROM = datetime(2026, 10, 22, 10, 15)
CLOSED_TO = datetime(2026, 10, 22, 10, 19, 59)       # inside the closed 10:15 5-minute bar
CANDLES = [["2026-10-22T10:15:00+0530", 1, 2, 0.5, 1.5, 100]]
SLOT_S = 0.4                                         # one historical slot at the 2.5/s target


class FakeClock:
    def __init__(self):
        self.t = 5000.0

    def perf_counter(self):
        return self.t

    monotonic = perf_counter

    def time(self):
        return self.t


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(kite_mod, "time", clock)

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz is None else NOW.astimezone(tz)
    monkeypatch.setattr(kite_mod, "datetime", Fixed)
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))

    async def acquire(_family):
        clock.t += SLOT_S                             # every grant waits one slot
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    state = {"gate": None}

    async def handler(request: httpx.Request):
        if state["gate"] is not None:
            await state["gate"].wait()
        if "/instruments/historical/" in request.url.path:
            return httpx.Response(200, json={"status": "success", "data": {"candles": CANDLES}})
        names = request.url.params.get_list("i")
        return httpx.Response(200, json={"status": "success", "data": {n: {"last_price": 1.0} for n in names}})
    client = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client.candle_cache = hd.HistoryDays(None, now=lambda: NOW)
    rows: list[dict] = []
    client.upstream_observer = lambda **fields: rows.append(fields)
    return client, clock, state, rows


async def _as(caller, coro):
    CALLER.set(caller)
    return await coro


def test_each_history_read_records_caller_key_outcome_queue_wait_and_data_age(recorded):
    client, clock, state, rows = recorded

    async def run():
        state["gate"] = asyncio.Event()
        reads = [asyncio.ensure_future(_as(name, client.historical(256265, "5minute", FROM, CLOSED_TO, oi=False)))
                 for name in ("server-chart", "orchestrator-candles")]   # T-3289: a bulk read joins a page read's call
        for _ in range(3):
            await asyncio.sleep(0)
        state["gate"].set()
        await asyncio.gather(*reads)
        state["gate"] = None
        await _as("signal-engine", client.historical(256265, "5minute", FROM, CLOSED_TO, oi=False))
    asyncio.run(run())
    by_caller = {r["caller"]: r for r in rows}
    assert set(by_caller) == {"orchestrator-candles", "server-chart", "signal-engine"} and len(rows) == 3
    miss, joined, hit = by_caller["server-chart"], by_caller["orchestrator-candles"], by_caller["signal-engine"]
    assert {r["family"] for r in rows} == {"historical"} and {r["key"] for r in rows} == {"historical:256265:5minute"}
    assert (miss["outcome"], joined["outcome"], hit["outcome"]) == ("miss", "coalesced", "hit")
    assert miss["queue_wait_ms"] == pytest.approx(SLOT_S * 1000)      # the slot this read's Kite call waited for
    assert joined["queue_wait_ms"] == 0 and hit["queue_wait_ms"] == 0
    assert hit["data_age_s"] == pytest.approx((NOW.replace(tzinfo=None) - datetime(2026, 10, 22, 10, 15)).total_seconds())


def test_each_quote_read_records_hit_miss_and_how_old_the_cached_answer_is(recorded):
    client, clock, state, rows = recorded

    async def run():
        await _as("orchestrator", client.quote(["NSE:INFY", "NSE:TCS"]))
        clock.t += 0.5                                               # inside QUOTE_CACHE_TTL
        await _as("orchestrator-candles", client.quote(["NSE:INFY"]))
        await _as("server", client.quote(["NSE:INFY", "NSE:WIPRO"]))
    asyncio.run(run())
    first, cached, partial = rows
    assert (first["caller"], first["family"], first["key"], first["outcome"]) == ("orchestrator", "quote",
                                                                                  "quote:NSE:INFY+1", "miss")
    assert first["queue_wait_ms"] == pytest.approx(SLOT_S * 1000) and first["data_age_s"] == 0
    assert (cached["outcome"], cached["queue_wait_ms"], cached["data_age_s"]) == ("hit", 0, 0.5)
    assert partial["outcome"] == "partial" and partial["data_age_s"] == 0.5
