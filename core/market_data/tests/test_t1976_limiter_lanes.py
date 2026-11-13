"""T-1976 (live 26 Oct: Kite historical pinned at the limiter target all session, ~59 s waited per minute, 1044 of 1271
calls from decisions' candle refreshes; quotes 38-45 s waited per minute).

Root cause: market-data's per-family queue was first come, first served, so a capture gap refill (signal-engine) or an
open-position quote (decisions' provider) waited behind every bulk candle refresh already queued, and nobody could see
which caller waited how long. Now the queue is ordered by lane (urgent, normal, bulk; kite_limits.yaml `lanes`) with
the same slot spacing (the budget is unchanged), and every Kite call records its lane and slot wait per caller (the
kite_market_request event and /health kite_queue_waits). These tests fail on the old code (the urgent call waited 11
slots instead of 2, and no wait was recorded). Fake Kite transport, fake clock: one historical slot = 0.4 s (2.5/s)."""
from __future__ import annotations

import asyncio

import httpx
import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import CALLER, KiteClient

SLOT_S = 1 / 2.0          # the historical target of kite_limits.yaml (2.0 per second, T-3440)


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def perf_counter(self):
        return self.t

    monotonic = perf_counter

    def time(self):
        return self.t


@pytest.fixture
def lanes_client(tmp_path, monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(kite_mod, "time", clock)
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    order: list[str] = []
    first_held = {"gate": None}

    async def acquire(family):
        """The shared limiter, faked: the first grant waits for the test, every grant takes one slot of time."""
        if first_held["gate"] is not None:
            gate, first_held["gate"] = first_held["gate"], None
            await gate.wait()
        clock.t += SLOT_S
        order.append(CALLER.get())
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    events: list[dict] = []

    def handler(request):
        if "/instruments/historical/" in request.url.path:
            return httpx.Response(200, json={"status": "success", "data": {"candles": []}})
        names = request.url.params.get_list("i")
        return httpx.Response(200, json={"status": "success", "data": {n: {"last_price": 1.0} for n in names}})
    client = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client.request_observer = lambda **fields: events.append(fields)
    return client, clock, order, first_held, events


async def _as(caller, coro_fn):
    CALLER.set(caller)
    return await coro_fn()


def test_lanes_come_from_the_one_config_and_unknown_callers_are_normal():
    assert kite_limiter.lane_for("signal-engine") == "urgent" and kite_limiter.lane_for("orchestrator") == "urgent"
    assert kite_limiter.lane_for("orchestrator-candles") == "bulk" and kite_limiter.lane_for("backtest") == "bulk"
    assert kite_limiter.lane_for("server-chart") == "normal" and kite_limiter.lane_for(None) == "normal"


def test_an_urgent_history_call_takes_the_next_slot_ahead_of_queued_bulk_candle_refreshes(lanes_client):
    client, clock, order, first_held, events = lanes_client

    async def scenario():
        gate = asyncio.Event()
        first_held["gate"] = gate
        history = lambda token: (lambda: client._get(f"/instruments/historical/{token}/minute"))  # noqa: E731
        tasks = [asyncio.ensure_future(_as("orchestrator-candles", history(1)))]
        for _ in range(3):
            await asyncio.sleep(0)                            # the first bulk call now holds the slot
        tasks += [asyncio.ensure_future(_as("orchestrator-candles", history(i))) for i in range(2, 11)]
        tasks.append(asyncio.ensure_future(_as("signal-engine", history(99))))   # a capture gap refill
        for _ in range(3):
            await asyncio.sleep(0)                            # everyone is queued
        gate.set()
        await asyncio.gather(*tasks)
    asyncio.run(scenario())
    assert order[:2] == ["orchestrator-candles", "signal-engine"], f"grant order {order}"
    assert len(order) == 11 and clock.t == pytest.approx(1000.0 + 11 * SLOT_S)       # same budget: 11 slots
    waits = client.queue_waits["historical"]
    assert waits["signal-engine"]["lane"] == "urgent" and waits["orchestrator-candles"]["lane"] == "bulk"
    assert waits["signal-engine"]["wait_ms_max"] == pytest.approx(2 * SLOT_S * 1000)     # old code: 11 slots
    assert waits["orchestrator-candles"]["calls"] == 10
    urgent = [e for e in events if e["caller"] == "signal-engine"]
    assert urgent and urgent[0]["family"] == "historical" and urgent[0]["lane"] == "urgent"
    assert urgent[0]["queue_wait_ms"] == pytest.approx(2 * SLOT_S * 1000)


def test_a_shared_quote_batch_queues_in_the_highest_lane_among_its_readers(lanes_client):
    client, clock, order, first_held, events = lanes_client

    async def scenario():
        bulk = asyncio.ensure_future(_as("orchestrator-candles", lambda: client.quote(["NSE:INFY"])))
        urgent = asyncio.ensure_future(_as("orchestrator", lambda: client.quote(["NSE:TCS"])))   # joins the batch
        return await asyncio.gather(bulk, urgent)
    first, second = asyncio.run(scenario())
    assert first == {"NSE:INFY": {"last_price": 1.0}} and second == {"NSE:TCS": {"last_price": 1.0}}
    quote_events = [e for e in events if e["family"] == "quote"]
    assert len(quote_events) == 1 and quote_events[0]["lane"] == "urgent"


def test_the_gate_serves_urgent_then_normal_then_bulk_and_skips_a_cancelled_waiter():
    gate, served = kite_limiter.LaneGate(), []

    async def take(name, lane, hold=None):
        async with gate.slot(lane):
            served.append(name)
            if hold is not None:
                await hold.wait()

    async def scenario():
        release = asyncio.Event()
        holder = asyncio.ensure_future(take("holder", "bulk", release))
        await asyncio.sleep(0)
        waiters = [asyncio.ensure_future(take(n, lane)) for n, lane in
                   (("bulk-1", "bulk"), ("normal-1", "normal"), ("gone", "urgent"), ("urgent-1", "urgent"), ("bulk-2", "bulk"))]
        await asyncio.sleep(0)
        assert gate.waiting() == {"urgent": 2, "normal": 1, "bulk": 2}
        waiters[2].cancel()
        release.set()
        await asyncio.gather(holder, *waiters, return_exceptions=True)
    asyncio.run(scenario())
    assert served == ["holder", "urgent-1", "normal-1", "bulk-1", "bulk-2"]
