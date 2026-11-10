"""T-3289: a page's history read must never wait behind the queued bulk reads (candle refreshes, replay-lab).

Root cause: the lanes ordered the waiters (T-1976), but a read whose range was already being fetched JOINED that
in-flight fetch, and the fetch waits for its slot in its starter's lane. A server-chart read of a token a bulk read was
fetching therefore waited behind every bulk read queued ahead of that fetch. Now a reader joins only a fetch queued in
its own lane or a higher one; otherwise it makes its own call in the one shared budget. Fake Kite transport and limiter
(each grant one 0.4 s slot); SIMULATED key and token; no network."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from market_data.kite import CALLER
from market_data.tests.test_t1976_limiter_lanes import SLOT_S, _as, lanes_client  # noqa: F401 - the fixture

async def _until(check, tries: int = 400) -> None:
    """Let the readers reach the queue: a held-day lookup runs in a thread first, so yielding once is not enough.
    Bounded; a condition that never holds (the old code: the page read joined instead of queuing) just moves on."""
    for _ in range(tries):
        if check():
            return
        await asyncio.sleep(0.005)


def _queued(client, lane: str) -> int:
    gate = client._gates.get("historical")
    return gate.waiting()[lane] if gate is not None else 0


START, END = datetime(2026, 11, 6, 10, 0), datetime(2026, 11, 6, 11, 0, 30)   # past, settled, a clear-edged window


@pytest.mark.parametrize("end", [END, datetime(2026, 11, 6, 11, 0)], ids=["day-pieces", "exact-window"])
def test_a_page_read_is_served_ahead_of_queued_bulk_reads_even_for_a_token_bulk_is_fetching(lanes_client, end):
    client, clock, order, first_held, _events = lanes_client
    done: list[str] = []

    def read(token):
        async def go():
            await client.historical(token, "minute", START, end)
            done.append(f"{CALLER.get()}:{token}")
        return go

    async def scenario():
        gate = asyncio.Event()
        first_held["gate"] = gate
        tasks = [asyncio.ensure_future(_as("orchestrator-candles", read(1)))]
        await _until(lambda: "historical" in client._gates and client._gates["historical"]._busy)   # holds the slot
        tasks += [asyncio.ensure_future(_as("replay-lab", read(t))) for t in range(2, 8)]
        tasks.append(asyncio.ensure_future(_as("orchestrator-candles", read(9))))   # bulk is fetching token 9 ...
        await _until(lambda: _queued(client, "bulk") == 7)
        tasks.append(asyncio.ensure_future(_as("server-chart", read(9))))           # ... when a page asks for it
        await _until(lambda: _queued(client, "normal") == 1)
        gate.set()
        await asyncio.gather(*tasks)
    asyncio.run(scenario())
    # old code: the page read joined the bulk fetch of token 9 and was answered last, after 8 slots
    assert order[:2] == ["orchestrator-candles", "server-chart"], f"grant order {order}"
    assert done.index("server-chart:9") <= 1, f"answer order {done}"
    waits = client.queue_waits["historical"]
    assert waits["server-chart"]["lane"] == "normal"
    assert waits["server-chart"]["wait_ms_max"] == pytest.approx(2 * SLOT_S * 1000)


def test_a_bulk_read_still_joins_a_page_reads_fetch(lanes_client):
    """The other way round costs nothing: the bulk read waits on the higher-lane call already queued (one Kite call)."""
    client, _clock, order, first_held, _events = lanes_client

    async def scenario():
        gate = asyncio.Event()
        first_held["gate"] = gate
        tasks = [asyncio.ensure_future(_as("orchestrator-candles", lambda: client.historical(1, "minute", START, END)))]
        await _until(lambda: "historical" in client._gates and client._gates["historical"]._busy)
        tasks.append(asyncio.ensure_future(_as("server-chart", lambda: client.historical(9, "minute", START, END))))
        await _until(lambda: _queued(client, "normal") == 1)
        tasks.append(asyncio.ensure_future(_as("replay-lab", lambda: client.historical(9, "minute", START, END))))
        await _until(lambda: _queued(client, "bulk") == 1, tries=40)   # it joins instead: never queues
        gate.set()
        await asyncio.gather(*tasks)
    asyncio.run(scenario())
    assert order == ["orchestrator-candles", "server-chart"]
