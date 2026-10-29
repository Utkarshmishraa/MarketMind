"""T-1748: off-market a read never starts a Kite rebuild of a chain or index list built once the bars were final.

Root cause (batch 2 group 1, 24 Oct): T-1690 served an off-market build at once whatever its age, but ``_cached`` still
started one background Kite rebuild on every read past the 3 s TTL, all weekend, for values that cannot change until
the next pre-open. Now a build made at or after market_schedule.settled_since (close + settle) is final: no rebuild.
A build made in the settle window (or in session) still refreshes once. SIMULATED Kite, fixed clock, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from insight_data.domain.chain_view import build_is_final
from insight_data.options import IST
from insight_data.tests.test_t1175_chain_freshness import _router, clock  # noqa: F401 - fixture
from insight_data.tests.test_t1690_quiet_market_serve import SAT, QuietKite

SETTLING = datetime(2026, 10, 23, 15, 42, tzinfo=IST)   # Fri: F&O closed 15:40, bars final 15:45


@pytest.mark.parametrize("read", ["chain", "indices"])
def test_reads_of_a_final_build_never_ask_kite_again(clock, tmp_path, read):  # noqa: F811
    """Old code: each of the 20 reads past the TTL started a background rebuild (one Kite quote round each)."""
    kite = QuietKite()
    data, router = _router(kite, tmp_path)
    clock.now = SAT
    get = (lambda: router.option_chain("NIFTY")) if read == "chain" else router.indices

    async def run():
        await get()
        built = kite.quote_calls
        for _ in range(20):
            clock.t += 60
            await get()
        await asyncio.gather(*data._refresh_tasks.values())   # old code: these rebuilds asked Kite
        return built

    built = asyncio.run(run())
    assert kite.quote_calls == built


def test_a_build_made_while_the_bars_were_settling_is_refreshed_once(clock, tmp_path):  # noqa: F811
    kite = QuietKite()
    data, router = _router(kite, tmp_path)

    async def run():
        clock.now = SETTLING
        await router.option_chain("NIFTY")
        built = kite.quote_calls
        clock.now, clock.t = SAT, clock.t + 10
        await router.option_chain("NIFTY")
        await data._refresh_tasks["chain:NIFTY:"]       # the one background rebuild
        after_refresh = kite.quote_calls
        clock.t += 10
        await router.option_chain("NIFTY")
        return built, after_refresh

    built, after_refresh = asyncio.run(run())
    assert after_refresh > built                       # the settling build was replaced once
    assert kite.quote_calls == after_refresh           # the replacement is final: no further rebuild


def test_final_needs_a_settled_instant_and_a_build_at_or_after_it():
    settled = datetime(2026, 10, 23, 15, 45, tzinfo=IST)
    assert build_is_final(SAT, settled) and build_is_final(settled, settled)
    assert not build_is_final(SETTLING, settled)
    assert not build_is_final(SAT, None) and not build_is_final(None, settled)
