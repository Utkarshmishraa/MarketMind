"""T-1648 (post-deploy smoke of 387f5b60, 24 Oct 2026: the Dashboard's first card after 8.5 s). The Dashboard draws its
cards once the pre-market plan answered; a plan older than 120 s is rebuilt while the reader waits, and its ``contexts``
source (the NIFTY / BANKNIFTY market context) waited for two Insight fetches: outside the session with Kite logged out no
answer is "good", so the serve-while-refreshing path never applied, and every build logged "contexts TimeoutError" at the
plan's 8 s source limit (cold plan reads measured 7.6-8.4 s live). The plan now reads the market context without
waiting: the newest answer this process has, or NOT_READ_YET, and one background refresh. Fails on the old code (``get``
had no ``wait``; the plan waited for the fetch)."""
from __future__ import annotations

import asyncio
import copy
import inspect
import time

from orchestrator import market_context as mc
from orchestrator import premarket_plan as pp
from orchestrator import premarket_plan_router
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase


def _svc(fetch):
    cfg = copy.deepcopy(mc.DEFAULTS)
    cfg["cache_seconds"], cfg["serve_while_refreshing_seconds"] = 15, 120
    svc = mc.MarketContext(cfg, client_factory=lambda timeout: None)
    svc._fetch = fetch
    return svc


def test_t1648_a_reader_that_cannot_wait_gets_not_read_yet_then_the_answer_and_one_refresh():
    calls: list[str] = []

    async def run():
        release = asyncio.Event()

        async def slow_expired(symbol):   # Insight with Kite logged out, answering late
            calls.append(symbol)
            await release.wait()
            return {"symbol": symbol, "available": False, "reason": "KITE_SESSION_EXPIRED"}

        svc = _svc(slow_expired)
        t0 = time.monotonic()
        first = await svc.get("NIFTY", wait=False)
        again = await svc.get("NIFTY", wait=False)
        await asyncio.sleep(0)   # the background refresh has started
        assert time.monotonic() - t0 < 0.5, "the reader did not wait for Insight"
        assert first == {"symbol": "NIFTY", "available": False, "reason": "NOT_READ_YET"}
        assert again["reason"] == "NOT_READ_YET" and calls == ["NIFTY"], "one background refresh, not one per read"
        release.set()
        await svc._refreshing["NIFTY"]
        later = await svc.get("NIFTY", wait=False)
        assert later["available"] is False and later["reason"] == "KITE_SESSION_EXPIRED" and calls == ["NIFTY"]
        # a waiting reader (the NIFTY card, /market-context) still waits for a fetch when nothing fresh is held
        svc._cache["NIFTY"] = (time.monotonic() - 60, later)
        waited = await svc.get("NIFTY")
        assert waited["reason"] == "KITE_SESSION_EXPIRED" and calls == ["NIFTY", "NIFTY"]

    asyncio.run(run())


def test_t1648_the_last_good_answer_is_served_with_its_own_age_when_nothing_newer_is_held():
    # in session (Thu 22 Oct 2026 11:00 IST) an hour-old non-live answer is stale; off-market the same session's data
    # is the last close data (G7, test_g7_time_awareness.py), so the clock is fixed here, never the wall clock
    from datetime import datetime
    from orchestrator import clock as clk
    from orchestrator.clock import IST

    async def run():
        good = {"symbol": "NIFTY", "available": True, "as_of": "2026-10-22T10:00:00+05:30", "live": False}

        async def never(symbol):
            await asyncio.sleep(3600)

        svc = _svc(never)
        svc._last_good["NIFTY"] = (time.monotonic() - 900, good)
        got = await svc.get("NIFTY", wait=False)
        assert got["available"] is True and got["refreshing"] is True
        assert got["stale"] is True and got["age_seconds"] > 0   # its own age: never shown fresher than it is
        svc._refreshing["NIFTY"].cancel()

    with clk.use(clk.ManualClock(datetime(2026, 10, 22, 11, 0, tzinfo=IST))):
        asyncio.run(run())


def test_t1648_the_plan_reads_the_market_context_without_waiting_and_says_not_read_yet_in_words():
    src = inspect.getsource(premarket_plan_router.build_router)
    assert "mctx.get(s, wait=False)" in src, "the plan's contexts source must not wait on Insight"
    block = pp.backdrop_index("NIFTY", {"symbol": "NIFTY", "available": False, "reason": "NOT_READ_YET"}, None)
    assert "not read yet" in str(block) and "NOT_READ_YET" not in str(block)
