"""T-1267: GET /api/market/indices never waits for a Kite quote slot while a recent index list exists.

21 Oct session: the index list was cached 3 s with no serve-stale, so every request past the TTL rebuilt it inline and
queued behind the shared quote budget (p50 1.7 s, p95 5.2 s). Now an expired list up to LIVE_MAX_AGE_SECONDS (T-2752; was 30 s) old is
answered at once (one background rebuild), every row's age and label are judged at serve time from its own Kite
timestamp, and the payload says how old the build is. SIMULATED Kite only, fixed clock, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from market_data.chain import LIVE_MAX_AGE_SECONDS
from market_data.tests.test_t1175_chain_freshness import NOW, StrikeKite, _router, clock  # noqa: F401 - fixture


class BlockingKite(StrikeKite):
    """Answers the first index quote, then (``block``) every later quote call waits forever: a full quote budget."""

    def __init__(self):
        super().__init__(lambda k: "2026-10-05 10:59:59")
        self.block, self.calls = False, 0

    async def quote(self, names):
        self.calls += 1
        if self.block:
            await asyncio.Event().wait()
        if self.fail:
            from market_data.kite import KiteError
            raise KiteError("Kite request failed: ReadTimeout", "DISCONNECTED")
        return await super().quote(names)


def test_an_expired_index_list_is_served_at_once_with_its_age(clock, tmp_path):  # noqa: F811
    """Old code: past the 3 s TTL the read waited for the Kite rebuild (here: forever, so wait_for timed out)."""
    kite = BlockingKite()
    data, router = _router(kite, tmp_path)
    kite.index_stamps.update({cfg["zerodha_symbol"]: "2026-10-05 10:59:59" for cfg in data.symbols.values()})

    async def run():
        first = await router.indices()
        kite.block = True
        clock.t += 5                                  # past the TTL, inside the serve-stale window
        clock.now = NOW + timedelta(seconds=5)
        served = await asyncio.wait_for(router.indices(), timeout=0.5)
        return first, served

    first, served = asyncio.run(run())
    assert first["served_stale"] is False and first["source"] == "KITE_LIVE" and first["cache_age_seconds"] == 0.0
    assert served["served_stale"] is True and served["cache_age_seconds"] == 5.0
    assert served["as_of"] == first["as_of"] and served["as_of"] is not None   # the rows' own Kite time, not restamped
    nifty = next(r for r in served["indices"] if r["symbol"] == "NIFTY")
    assert nifty["age_seconds"] == 6.0                # judged now (was 1.0 at build time)
    assert kite.calls == 2                            # exactly ONE background rebuild started


def test_a_served_list_whose_rows_aged_past_the_limit_is_stale_never_live(clock, tmp_path):  # noqa: F811
    kite = BlockingKite()
    data, router = _router(kite, tmp_path)

    async def run():
        await router.indices()
        clock.t += 1                                  # inside the TTL: the same build
        clock.now = NOW + timedelta(seconds=LIVE_MAX_AGE_SECONDS + 5)
        return await router.indices()

    later = asyncio.run(run())
    assert later["source"] == "KITE_STALE" and all(r["source"] == "KITE_STALE" for r in later["indices"])


def test_a_list_served_after_its_rebuild_failed_is_stale_and_says_why(clock, tmp_path):  # noqa: F811
    kite = BlockingKite()
    data, router = _router(kite, tmp_path)

    async def run():
        await router.indices()
        kite.fail = True
        clock.t += 5
        await router.indices()
        await data._refresh_tasks["indices"]
        return await router.indices()

    served = asyncio.run(run())
    assert served["served_stale"] is True and "ReadTimeout" in served["refresh_error"]
    assert served["source"] == "KITE_STALE"


def test_past_the_serve_stale_window_the_read_rebuilds_as_before(clock, tmp_path):  # noqa: F811
    kite = BlockingKite()
    data, router = _router(kite, tmp_path)

    async def run():
        await router.indices()
        clock.t += LIVE_MAX_AGE_SECONDS + 1           # T-2752: the window is the live limit
        return await router.indices()

    rebuilt = asyncio.run(run())
    assert rebuilt["served_stale"] is False and rebuilt["cache_age_seconds"] == 0.0 and kite.calls == 2


def test_the_recorder_read_still_waits_for_a_fresh_list(clock, tmp_path):  # noqa: F811
    """The minute recorder (data.indices) keeps the TTL-fresh read: it never stores a stale served list."""
    kite = BlockingKite()
    data, router = _router(kite, tmp_path)

    async def run():
        await router.indices()
        kite.block = True
        clock.t += 5
        try:
            await asyncio.wait_for(data.indices(), timeout=0.2)
        except asyncio.TimeoutError:
            return "waited"
        return "served"

    assert asyncio.run(run()) == "waited"
