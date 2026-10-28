"""T-1974 / T-2026 (live 28 Oct in session: GET /api/orchestrator/desk/watch 4.2 s, the watch read 2.6 s, budget 500 ms).

Root cause: the Desk's read-only NIFTY watch quotes the rule's contract through the Insight option chain, cached for its
10 s TTL; every watch read after the TTL waited for the chain read (review B: option quotes p50 1.65 s in session, the
client deadline 3 s), and it read the stored daily bars on the event loop. Now a Desk read (liquidity.build_read, as the
/monitor build and /inbox already use) is answered with the chain it holds while one background read refreshes it; the
chain is still judged by its own timestamp (an old chain is NO_QUOTE); with no chain held, a failed read held, a chain
older than the stale window, or any approval / worker read, it waits as before. SIMULATED chain; no Kite, no network."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from orchestrator import clock as clk
from orchestrator.ideas import liquidity
from orchestrator.tests.test_liquidity_quote import FakeClient, chain, clean_cache  # noqa: F401  (autouse fixture)

pytestmark = pytest.mark.timing

BUDGET_MS = json.loads((Path(__file__).resolve().parents[2] / "config" / "ui" / "perf-budget.json")
                       .read_text("utf-8"))["apiP95Ms"]["decisions"]
SLOW_CHAIN_S = 1.65          # review B: Insight option quotes p50 in session
EXPIRY = "2026-10-27"


def test_a_desk_read_is_answered_with_the_chain_it_holds_and_refreshes_it_once():
    calls: list[str] = []
    slow = lambda timeout: FakeClient(calls, chain(), delay=SLOW_CHAIN_S)  # noqa: E731
    manual = clk.ManualClock(datetime(2026, 10, 26, 4, 40, tzinfo=timezone.utc))

    async def run():
        held = await liquidity.fetch_chain("X", EXPIRY, slow)          # nothing held yet: this read waits
        assert held is not None and len(calls) == 1
        manual.advance(liquidity._ttl() + 1)
        t = time.perf_counter()
        with liquidity.build_read():
            got = await liquidity.fetch_chain("X", EXPIRY, slow)
        ms = (time.perf_counter() - t) * 1000
        print(f"T-1974 Desk chain read past the TTL: {ms:.0f} ms (chain read {SLOW_CHAIN_S} s)")
        assert got is held and ms <= BUDGET_MS, ms     # old code: waited SLOW_CHAIN_S
        with liquidity.build_read():                    # a second reader joins the same refresh, never starts another
            await liquidity.fetch_chain("X", EXPIRY, slow)
        await asyncio.gather(*list(liquidity._INFLIGHT.values()))
        assert len(calls) == 2
        with liquidity.build_read():                    # the refresh landed: fresh again
            assert await liquidity.fetch_chain("X", EXPIRY, slow) is not held
        assert len(calls) == 2
        # an approval / worker read past the TTL still waits for a fresh chain (fail closed)
        manual.advance(liquidity._ttl() + 1)
        t = time.perf_counter()
        await liquidity.fetch_chain("X", EXPIRY, slow)
        assert time.perf_counter() - t >= SLOW_CHAIN_S * 0.9 and len(calls) == 3
        # past the stale window a Desk read waits too
        manual.advance(liquidity._ttl_stale() + 1)
        with liquidity.build_read():
            await liquidity.fetch_chain("X", EXPIRY, slow)
        assert len(calls) == 4
    with clk.use(manual):
        asyncio.run(run())


def test_a_failed_chain_read_held_is_never_served_without_waiting():
    calls: list[str] = []
    manual = clk.ManualClock(datetime(2026, 10, 26, 4, 40, tzinfo=timezone.utc))

    async def run():
        assert await liquidity.fetch_chain("X", EXPIRY, lambda t: FakeClient(calls, chain(), fail=True)) is None
        manual.advance(liquidity._ttl() + 1)
        with liquidity.build_read():
            got = await liquidity.fetch_chain("X", EXPIRY, lambda t: FakeClient(calls, chain()))
        assert got is not None and len(calls) == 2    # asked again and waited: no chain was held
    with clk.use(manual):
        asyncio.run(run())


def test_the_watch_reads_its_quote_inside_a_desk_read_and_its_daily_bars_off_the_loop():
    """The watch's quote goes through build_read and _prev_context runs in a worker thread (source contract)."""
    import inspect

    from orchestrator import desk_watch_router
    src = inspect.getsource(desk_watch_router)
    assert "with liquidity.build_read():" in src
    assert 'ideas_service._prev_context("NIFTY 50", today) if' not in src   # old: called on the event loop
