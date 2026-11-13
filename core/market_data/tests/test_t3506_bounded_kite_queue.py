"""T-3506 (review 13 Nov 2026): the Kite slot queue was unbounded (LaneGate._waiting), a read had no limit on its wait
before the HTTP timeout, and a caller cancelled while its worker thread waited for the shared slot still took that slot.

Now (kite_limits.yaml ``queue``, UNCALIBRATED): at most ``max_waiters`` wait per gate (a more urgent newcomer takes the
place of the latest least-urgent waiter), each lane waits at most ``max_wait_seconds`` (the queue plus the shared
spacing), a refusal spends no slot, and a cancelled waiter's worker gives its slot up. Fixed clocks, mocked sleeps and
an in-memory lock stand-in; no network, no real waiting. Fails on the code before T-3506 (no bound, no refusal, the
abandoned worker writes its grant).
"""
from __future__ import annotations

import asyncio
import threading

import httpx
import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import KiteClient, KiteError


@pytest.fixture
def limiter_dir(tmp_path, monkeypatch):
    for name in ("KITE_LIMITER_DIR", "KITE_LIMIT_QUOTE_PER_SECOND", "KITE_LIMIT_HISTORICAL_PER_SECOND",
                 "KITE_LIMIT_OTHER_PER_SECOND"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path))
    return tmp_path


class Clock:
    """A fixed clock that moves only when the limiter sleeps."""

    def __init__(self, at: float = 1000.0):
        self.at, self.sleeps = at, []

    def now(self) -> float:
        return self.at

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.at += seconds


def _next_slot(path) -> float:
    return float(path.read_text().strip())


# ------------------------------------------------------------------------------------------------- the config bounds
def test_the_bounds_come_from_kite_limits_yaml_and_a_bad_block_fails_closed(tmp_path):
    assert kite_limiter.QUEUE["max_waiters"] >= 1
    assert set(kite_limiter.QUEUE["max_wait_seconds"]) == set(kite_limiter.LANES)
    assert kite_limiter.max_wait("urgent") <= kite_limiter.max_wait("normal") <= kite_limiter.max_wait("bulk")
    assert kite_limiter.max_wait("an-unknown-lane") == kite_limiter.max_wait(kite_limiter.DEFAULT_LANE)
    for bad in ("queue: {max_waiters: 0, max_wait_seconds: {urgent: 1, normal: 1, bulk: 1}}",
                "queue: {max_waiters: 5, max_wait_seconds: {urgent: 1, normal: 1}}",
                "queue: {max_waiters: 5, max_wait_seconds: {urgent: 0, normal: 1, bulk: 1}}", "families: {}"):
        path = tmp_path / "limits.yaml"
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            kite_limiter._load_queue(path)


# --------------------------------------------------------------------------------------- the in-process queue (gate)
def test_a_full_gate_refuses_a_newcomer_of_the_same_or_lower_lane_and_stays_bounded():
    gate = kite_limiter.LaneGate(max_waiters=2)

    async def scenario():
        release = asyncio.Event()

        async def take(lane, hold=None):
            async with gate.slot(lane):
                if hold is not None:
                    await hold.wait()
        holder = asyncio.ensure_future(take("normal", release))
        await asyncio.sleep(0)
        waiters = [asyncio.ensure_future(take("normal")) for _ in range(2)]
        await asyncio.sleep(0)
        for lane in ("normal", "bulk"):
            with pytest.raises(kite_limiter.KiteQueueFull):
                await gate._enter(lane)
        assert sum(gate.waiting().values()) == 2 and len(gate._waiting) == 2 and gate.refused == 2
        release.set()
        await asyncio.gather(holder, *waiters)
    asyncio.run(scenario())


def test_an_urgent_newcomer_takes_the_place_of_the_latest_bulk_waiter():
    gate, served = kite_limiter.LaneGate(max_waiters=2), []

    async def scenario():
        release = asyncio.Event()

        async def take(name, lane, hold=None):
            async with gate.slot(lane):
                served.append(name)
                if hold is not None:
                    await hold.wait()
        holder = asyncio.ensure_future(take("holder", "normal", release))
        await asyncio.sleep(0)
        bulk = [asyncio.ensure_future(take(f"bulk-{i}", "bulk")) for i in (1, 2)]
        await asyncio.sleep(0)
        urgent = asyncio.ensure_future(take("urgent", "urgent"))
        await asyncio.sleep(0)
        assert gate.waiting() == {"urgent": 1, "normal": 0, "bulk": 1}
        release.set()
        return await asyncio.gather(holder, *bulk, urgent, return_exceptions=True)
    results = asyncio.run(scenario())
    assert isinstance(results[2], kite_limiter.KiteQueueFull)   # bulk-2, the latest of the lowest lane, gave its place
    assert served == ["holder", "urgent", "bulk-1"]


def test_a_waiter_past_its_max_wait_is_refused_and_the_turn_passes_on():
    gate, served = kite_limiter.LaneGate(), []

    async def scenario():
        release = asyncio.Event()

        async def take(name, lane, max_wait=None, hold=None):
            async with gate.slot(lane, max_wait):
                served.append(name)
                if hold is not None:
                    await hold.wait()
        holder = asyncio.ensure_future(take("holder", "normal", hold=release))
        await asyncio.sleep(0)
        late = asyncio.ensure_future(take("late", "urgent", max_wait=0))   # no time left in the queue
        patient = asyncio.ensure_future(take("patient", "bulk"))
        await asyncio.sleep(0)
        with pytest.raises(kite_limiter.KiteQueueTimeout):
            await late
        release.set()
        await asyncio.gather(holder, patient)
    asyncio.run(scenario())
    assert served == ["holder", "patient"] and gate.timed_out == 1 and not gate._busy


# -------------------------------------------------------------------------------------------- the shared slot (lock)
def test_a_slot_further_away_than_the_limit_is_refused_and_not_taken(limiter_dir):
    clock, path = Clock(), limiter_dir / "quote.next"
    kite_limiter.acquire_sync("quote", clock.now, clock.sleep)                   # takes slot 1, next one step later
    nxt = _next_slot(path)
    with kite_limiter.wait_limit(0.5):                                           # the quote step is 1 / 0.67 s
        with pytest.raises(kite_limiter.KiteQueueTimeout):
            kite_limiter.acquire_sync("quote", clock.now, clock.sleep)
    assert _next_slot(path) == nxt and clock.sleeps == []                        # nothing waited, nothing spent
    with kite_limiter.wait_limit(5.0):
        granted = kite_limiter.acquire_sync("quote", clock.now, clock.sleep)
    assert granted == pytest.approx(nxt)                                         # within the limit: waited and granted


def test_an_abandoned_worker_gives_its_slot_up_unwritten(limiter_dir):
    clock, path = Clock(), limiter_dir / "quote.next"
    kite_limiter.acquire_sync("quote", clock.now, clock.sleep)
    nxt = _next_slot(path)
    gone = threading.Event()

    def sleep(seconds):          # the caller is cancelled while its worker sleeps for the slot
        clock.sleep(seconds)
        gone.set()
    with pytest.raises(kite_limiter._Abandoned):
        kite_limiter.acquire_sync("quote", clock.now, sleep, abandoned=gone)
    assert _next_slot(path) == nxt                                               # the next caller gets that slot
    assert clock.sleeps and max(clock.sleeps) <= kite_limiter.CANCEL_POLL_S      # it checked while it waited
    assert kite_limiter.acquire_sync("quote", clock.now, clock.sleep) == pytest.approx(nxt)


def test_a_cancelled_async_acquire_tells_its_worker_to_give_up(monkeypatch):
    seen = {}
    started, finish = threading.Event(), threading.Event()

    def worker(family, now, sleep, account, *, abandoned):
        seen["abandoned"] = abandoned
        started.set()
        finish.wait(5)
        return 0.0
    monkeypatch.setattr(kite_limiter, "acquire_sync", worker)

    async def scenario():
        task = asyncio.ensure_future(kite_limiter.acquire("quote"))
        await asyncio.to_thread(started.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert seen["abandoned"].is_set()
        finish.set()
    asyncio.run(scenario())


# ------------------------------------------------------------------------------------ market-data answers BUSY at once
def test_market_data_answers_busy_without_a_kite_call_when_the_wait_would_be_too_long(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"status": "success", "data": {"NSE:INFY": {"last_price": 1.0}}})

    async def slow(_family):
        raise kite_limiter.KiteQueueTimeout("the next Kite slot is 99.0 s away (at most 60 s)")
    monkeypatch.setattr(kite_limiter, "acquire", slow)
    client = KiteClient(tmp_path, httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def scenario():
        with pytest.raises(KiteError) as caught:
            await client._get("/quote", {"i": ["NSE:INFY"]})
        return caught.value
    error = asyncio.run(scenario())
    assert error.status == kite_mod.BUSY and calls == []
    assert client.queue_refused == {"quote": {"full": 0, "timed_out": 1}}
    gate = next(iter(client._gates.values()))
    assert not gate._busy and gate._waiting == []                                 # the queue is free for the next read
