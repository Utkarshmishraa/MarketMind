"""T-2752 (perf probe 5 Nov: /api/market/indices over its 500 ms budget; option-context reads the same list): the index
list was served from its last build only up to 30 s old, while the minute Recorder builds it every 60 s, so a read
30-60 s after the Recorder's build (or after a late pass) waited for an inline Kite build (indices + VIX + the NIFTY 50
constituents, one /quote call behind the shared quote budget). Now a held list under the live limit
(LIVE_MAX_AGE_SECONDS) is answered at once while ONE background rebuild runs; every row is still judged from its own
Kite stamp. SIMULATED Kite (blocks every later call), fixed clock, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from market_data.tests.test_t1175_chain_freshness import NOW, _router, clock  # noqa: F401 - fixture
from market_data.tests.test_t1267_indices_serve_stale import BlockingKite


def test_a_read_45_s_after_the_recorder_build_never_waits_on_kite(clock, tmp_path):  # noqa: F811
    """Old code: 45 s > the 30 s window, so the read waited for the blocked Kite build (wait_for timed out)."""
    kite = BlockingKite()
    data, router = _router(kite, tmp_path)
    kite.index_stamps.update({cfg["zerodha_symbol"]: "2026-10-05 10:59:59" for cfg in data.symbols.values()})

    async def run():
        await data.indices()                          # the minute Recorder's build
        kite.block = True                             # the quote budget is busy: a waiting read would never return
        clock.t += 45
        clock.now = NOW + timedelta(seconds=45)
        served = await asyncio.wait_for(router.indices(), timeout=0.2)
        again = await asyncio.wait_for(router.indices(), timeout=0.2)   # a second reader joins the one rebuild
        return served, again

    served, again = asyncio.run(run())
    assert served["served_stale"] is True and served["cache_age_seconds"] == 45.0
    nifty = next(r for r in served["indices"] if r["symbol"] == "NIFTY")
    assert nifty["age_seconds"] == 46.0 and nifty["source"] == "KITE_LIVE"   # judged now from its own Kite stamp
    assert again["cache_age_seconds"] == 45.0 and kite.calls == 2           # build + ONE background rebuild
