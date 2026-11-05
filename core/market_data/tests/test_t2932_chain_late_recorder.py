"""T-2932 (live 5 Nov 09:50-10:03: option-chain reads p95 1.37 s): when the Recorder's minute pass ran late (the quote
budget busy mid-morning), the front chain was off its schedule window and fell back to the 30 s reader window, so a
read 90-120 s after the last build waited for an inline Kite build on that busy budget. Now a chain read never waits on
Kite while a build under the live limit (LIVE_MAX_AGE_SECONDS) is held: it is served at once, labelled from its own
Kite stamps, while ONE background rebuild runs. SIMULATED Kite, fake clock, no sleeps."""
from __future__ import annotations

import asyncio
import time

from market_data import chain as chain_mod
from market_data.tests.test_t951_insight_chain_queue import setup  # noqa: F401 - the T-951 fixture (clock, kite)

KEY = "chain:NIFTY:"


def test_a_read_while_the_recorder_is_late_is_served_from_the_held_chain(setup):  # noqa: F811
    """Old code: 95 s after the Recorder's last build the chain was off schedule, its window 30 s, and the read waited
    on the (here: held) Kite build: asyncio.wait_for times out."""
    clock, kite, data, router = setup

    async def run():
        await data.option_chain("NIFTY", recorded=True)        # the Recorder's last minute build
        clock.t += chain_mod.RECORD_EVERY + chain_mod.CHAIN_SERVE_STALE + 5   # its next pass is late
        kite.gate = asyncio.Event()                            # Kite is busy: a waiting read would block
        started = time.perf_counter()
        served = await asyncio.wait_for(router.option_chain("NIFTY"), 1.0)
        took = time.perf_counter() - started
        rebuilding = data._refresh_tasks[KEY]
        await asyncio.wait_for(router.option_chain("NIFTY"), 1.0)   # a second reader starts nothing new
        assert data._refresh_tasks[KEY] is rebuilding and not rebuilding.done()
        kite.gate.set()
        await rebuilding
        return took, served, await router.option_chain("NIFTY")

    took, served, after = asyncio.run(run())
    assert took < 0.2 and served["served_stale"] is True
    assert served["cache_age_seconds"] == chain_mod.RECORD_EVERY + chain_mod.CHAIN_SERVE_STALE + 5
    assert after["cache_age_seconds"] == 0.0 and kite.option_quote_calls == 2   # one build + ONE background rebuild


def test_the_oi_analytics_read_shares_the_no_wait_rule(setup):  # noqa: F811
    """/api/oi/analytics and /api/market/option-context read the same served chain (KiteSource.chain_and_analytics)."""
    clock, kite, data, router = setup

    async def run():
        await data.option_chain("NIFTY", recorded=True)
        clock.t += chain_mod.LIVE_MAX_AGE_SECONDS - 1
        kite.gate = asyncio.Event()
        chain, analytics = await asyncio.wait_for(router.chain_and_analytics("NIFTY"), 1.0)
        kite.gate.set()
        await data._refresh_tasks[KEY]
        return chain, analytics

    chain, analytics = asyncio.run(run())
    assert chain["served_stale"] is True and analytics["symbol"] == "NIFTY"
