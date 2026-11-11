"""T-1690 / T-1701: off-market, a read never waits for a Kite rebuild of values that cannot change.

Live Sat 24 Oct (perf probe, every 30 min): GET /api/oi/analytics/NIFTY 2.6 s and the index list ~1 s on every open.
Root cause: the served chain / index list was answered from the cache only while younger than 30 s (CHAIN_SERVE_STALE /
INDICES_SERVE_STALE, retired by T-2752); in session the minute recorder keeps it that young, off-market nothing does, so every read waited
for a full Kite rebuild (index quote + ~80 option quotes behind the shared quote budget). Now a build made after the
close that began the current quiet spell is served at once whatever its age (one background rebuild, as before);
in session, pre-open and on a build from before the close the 30 s window stands. SIMULATED Kite, fixed clock, no
network, no orders."""
from __future__ import annotations

import asyncio
import math
from datetime import datetime

import pytest

from market_data import chain as chain_mod
from market_data.chain import LIVE_MAX_AGE_SECONDS
from market_data.options import IST
from shared.session import quiet_since
from market_data.tests.test_t1175_chain_freshness import StrikeKite, _router, clock  # noqa: F401 - fixture

FRI_LIVE = datetime(2026, 10, 23, 15, 0, tzinfo=IST)      # Friday, F&O session open
FRI_CLOSE = datetime(2026, 10, 23, 15, 40, tzinfo=IST)     # the F&O continuous close (CAS era)
SAT = datetime(2026, 10, 24, 12, 0, tzinfo=IST)            # weekend
MON_EARLY = datetime(2026, 10, 26, 8, 0, tzinfo=IST)       # trading day, before the pre-open
MON_PREOPEN = datetime(2026, 10, 26, 9, 5, tzinfo=IST)
MON_OPEN = datetime(2026, 10, 26, 11, 0, tzinfo=IST)
MON_FO_OPEN = datetime(2026, 10, 26, 9, 16, tzinfo=IST)   # one minute after the F&O open (T-3263)
MON_AFTER = datetime(2026, 10, 26, 16, 0, tzinfo=IST)


class QuietKite(StrikeKite):
    """Friday's last quotes; ``block`` makes every later quote call wait forever (Kite slow or the budget full)."""

    def __init__(self):
        super().__init__(lambda k: "2026-10-23 15:29:59")
        self.index_stamps = {"NSE:NIFTY 50": "2026-10-23 15:29:59"}
        self.block, self.quote_calls = False, 0

    async def instruments(self, exchange="NFO"):
        return [{**row, "expiry": "2026-10-27"} for row in await super().instruments(exchange)]

    async def quote(self, names):
        self.quote_calls += 1
        if self.block:
            await asyncio.Event().wait()
        return await super().quote(names)


# Review 24 Oct: chain and server each had a "quiet since" copy that disagreed (server ended the spell at the F&O open
# 09:15, chain at the CM pre-open 09:00; on an unverified day chain counted the weekday as a session). ONE rule now:
# shared.session.quiet_since. The same fixed clocks are asserted for the server caller in
# core/broker/tests/test_t1675_chart_tail_final.py.
QUIET_CLOCKS = [
    (datetime(2026, 10, 26, 9, 5, tzinfo=IST), None),               # Mon CM pre-open: quotes move from 09:00
    (datetime(2026, 10, 26, 8, 59, tzinfo=IST), FRI_CLOSE),         # Mon before the pre-open
    (datetime(2026, 10, 23, 15, 0, tzinfo=IST), None),              # Fri session
    (datetime(2026, 10, 23, 15, 55, tzinfo=IST), FRI_CLOSE),        # Fri CM post-close session (F&O closed 15:40)
    (datetime(2026, 10, 24, 12, 0, tzinfo=IST), FRI_CLOSE),         # weekend
    (datetime(2026, 10, 20, 12, 0, tzinfo=IST), datetime(2026, 10, 19, 15, 40, tzinfo=IST)),  # Tue 20 Oct holiday
    (datetime(2027, 1, 4, 12, 0, tzinfo=IST), None),                # unknown day (no verified 2027 calendar)
    (datetime(2027, 1, 2, 12, 0, tzinfo=IST), None),                # weekend after an unknown weekday: fail closed
]


@pytest.mark.parametrize("now, expected", QUIET_CLOCKS)
def test_quiet_since_on_the_shared_clocks(now, expected):
    """Old chain copy: Sat 2 Jan 2027 -> Fri 1 Jan 2027 15:40 (an UNKNOWN weekday counted as a session)."""
    assert quiet_since(now) == expected
    assert chain_mod.shared.session.quiet_since is quiet_since and not hasattr(chain_mod, "quiet_since")


def test_quiet_since_is_the_last_close_and_none_while_prices_can_move():
    assert quiet_since(SAT) == FRI_CLOSE
    assert quiet_since(MON_EARLY) == FRI_CLOSE
    assert quiet_since(MON_PREOPEN) is None and quiet_since(MON_OPEN) is None and quiet_since(FRI_LIVE) is None
    assert quiet_since(MON_AFTER) == datetime(2026, 10, 26, 15, 40, tzinfo=IST)


@pytest.mark.parametrize("read", ["chain", "indices"])
def test_off_market_an_old_build_after_the_close_is_served_at_once(clock, tmp_path, read):  # noqa: F811
    """Old code: 30 min after the build the read waited for the Kite rebuild (here forever, so wait_for timed out)."""
    kite = QuietKite()
    data, router = _router(kite, tmp_path)
    clock.now = SAT
    get = (lambda: router.option_chain("NIFTY")) if read == "chain" else router.indices

    async def run():
        first = await get()
        kite.block = True
        clock.t += 1800                                   # the next probe, 30 min later
        served = await asyncio.wait_for(get(), timeout=0.5)
        return first, served

    first, served = asyncio.run(run())
    calls_after_build = 2 if read == "chain" else 1      # chain: index + options quote; list: one quote
    assert served["served_stale"] is True and served["cache_age_seconds"] == 1800.0
    assert served["source"] == "KITE_CLOSED"                # honest: never live off-market
    stamp = "timestamp" if read == "chain" else "as_of"
    assert served[stamp] == first[stamp] and served[stamp] is not None   # its own Kite time, never restamped
    assert kite.quote_calls == calls_after_build            # T-1748: built after the bars were final: no rebuild


@pytest.mark.parametrize("built_at, read_at", [(FRI_LIVE, SAT), (SAT, MON_FO_OPEN), (SAT, MON_OPEN)])
def test_a_build_from_a_moving_market_or_a_read_in_one_still_waits(clock, tmp_path, built_at, read_at):  # noqa: F811
    """A build made in session (its values moved after it) or a read from the pre-open on keeps the in-session window
    (T-2932: LIVE_MAX_AGE_SECONDS, the live limit). T-3263: for an option chain the quiet spell lasts to the F&O open
    (options have no pre-open), so the read that waits is the one from 09:15 on (test_t3263_options_no_preopen)."""
    kite = QuietKite()
    data, router = _router(kite, tmp_path)

    async def run():
        clock.now = built_at
        await router.option_chain("NIFTY")
        kite.block = True
        clock.now, clock.t = read_at, clock.t + LIVE_MAX_AGE_SECONDS + 1
        try:
            await asyncio.wait_for(router.option_chain("NIFTY"), timeout=0.3)
        except asyncio.TimeoutError:
            return "waited"
        return "served"

    assert asyncio.run(run()) == "waited"


def test_the_build_time_is_recorded_per_key(clock, tmp_path):  # noqa: F811
    kite = QuietKite()
    data, router = _router(kite, tmp_path)
    clock.now = SAT
    asyncio.run(router.option_chain("NIFTY"))
    assert data._built_wall["chain:NIFTY:"] == SAT and math.isinf(data._serve_window("chain:NIFTY:", 30.0))
