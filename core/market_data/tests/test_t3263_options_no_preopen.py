"""T-3263: an option chain is held, labelled, from the last F&O close until the F&O open (options have no pre-open).

Live 11 Nov ~09:00: /api/market/option-context/{symbol} took 2.4 s. Root cause: ``quiet_since`` (the index and
futures rule) ends the quiet spell at the 09:00 equity pre-open, so from 09:00 the chain's serve window fell to
LIVE_MAX_AGE_SECONDS; yesterday's held chain was older than that and every read waited for a full Kite chain build
queued behind the Recorder's first pass. Options take no part in the F&O pre-open call auction (NSE/FAOP/74970
Annexure FAQ Q5, https://nsearchives.nseindia.com/content/circulars/FAOP74970.zip, read 12 Nov 2026; Q3: current-month
futures only), so no option quote can move before the F&O open (FO.open in core/config/session_schedule.yaml).
SIMULATED Kite, fixed clock, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from market_data.chain import LIVE_MAX_AGE_SECONDS, InsightData
from market_data.options import IST
from market_data.tests.test_t1175_chain_freshness import _router, clock  # noqa: F401 - fixture
from market_data.tests.test_option_quote import StockKite
from market_data.tests.test_t1690_quiet_market_serve import QuietKite
from market_data.tests.test_t1716_quotes_history_perf import SlowKite
from shared.session import options_quiet_since, quiet_since

MON_CLOSE = datetime(2026, 11, 9, 15, 40, tzinfo=IST)       # Mon 9 Nov: the F&O continuous close (Tue 10 Nov: holiday)
MON_EVENING = datetime(2026, 11, 9, 16, 0, tzinfo=IST)      # the after-close build of the chain
WED_PREOPEN = datetime(2026, 11, 11, 9, 5, tzinfo=IST)      # Wed 11 Nov: equity / futures pre-open
WED_OPEN = datetime(2026, 11, 11, 9, 16, tzinfo=IST)        # one minute after the F&O open


@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 11, 11, 8, 59, tzinfo=IST), MON_CLOSE),   # before any pre-open
    (WED_PREOPEN, MON_CLOSE),                                  # old rule: None (quotes "can move" from 09:00)
    (datetime(2026, 11, 11, 9, 14, 59, tzinfo=IST), MON_CLOSE),
    (datetime(2026, 11, 11, 9, 15, tzinfo=IST), None),         # the F&O open: options can trade
    (WED_OPEN, None),
    (datetime(2026, 11, 11, 15, 50, tzinfo=IST), datetime(2026, 11, 11, 15, 40, tzinfo=IST)),
    (datetime(2027, 1, 4, 9, 5, tzinfo=IST), None),            # unverified day: fail closed
])
def test_options_quiet_since_runs_to_the_fo_open(now, expected):
    assert options_quiet_since(now) == expected


def test_futures_and_index_keep_the_preopen_rule():
    assert quiet_since(WED_PREOPEN) is None        # futures move from the 09:00 pre-open: unchanged


class _Kite(QuietKite):
    def __init__(self):
        super().__init__()
        self.index_stamps = {"NSE:NIFTY 50": "2026-11-09 15:29:59"}

    async def instruments(self, exchange="NFO"):
        return [{**row, "expiry": "2026-11-17"} for row in await super().instruments(exchange)]


def _read_after_evening_build(clock, tmp_path, read_at):  # noqa: F811
    kite = _Kite()
    data, router = _router(kite, tmp_path)

    async def run():
        clock.now = MON_EVENING
        first = await router.option_chain("NIFTY")
        kite.block = True                                    # any Kite build now waits forever
        clock.now, clock.t = read_at, clock.t + 41 * 3600    # the next session's morning
        try:
            served = await asyncio.wait_for(router.option_chain("NIFTY"), timeout=0.3)
        except asyncio.TimeoutError:
            return first, None
        return first, served

    return asyncio.run(run())


def test_a_read_at_0905_is_served_from_the_held_chain_without_a_kite_build(clock, tmp_path):  # noqa: F811
    """Old code: the 09:05 read waited for a Kite build (here forever, so wait_for timed out)."""
    first, served = _read_after_evening_build(clock, tmp_path, WED_PREOPEN)
    assert served is not None, "the 09:05 read waited for a Kite chain build"
    assert served["timestamp"] == first["timestamp"] and served["served_stale"] is True   # yesterday's, never restamped
    assert served["source"] == "KITE_CLOSED"                 # labelled: never live before the F&O open


def test_a_read_at_0916_follows_the_live_freshness_rule(clock, tmp_path):  # noqa: F811
    """From the F&O open a build older than LIVE_MAX_AGE_SECONDS is not served: the read waits for a Kite build."""
    assert 41 * 3600 > LIVE_MAX_AGE_SECONDS
    _first, served = _read_after_evening_build(clock, tmp_path, WED_OPEN)
    assert served is None


# ── single option-quote reads (option_quotes, _optquote_batch, _drop_unservable_quotes) ──────────────────────────
FRI_EVENING = datetime(2026, 10, 23, 15, 50, tzinfo=IST)     # after Friday's F&O close (15:40)
MON_PREOPEN = datetime(2026, 10, 26, 9, 5, tzinfo=IST)       # Mon 26 Oct: equity / futures pre-open, options not open


class _BlockingStockKite(StockKite):
    """SIMULATED Kite: RELIANCE26OCT1400CE (and a stock future); ``block`` makes every later quote call wait forever."""
    block = False

    async def quote(self, names):
        if self.block:
            self.quotes.append(list(names))
            await asyncio.Event().wait()
        return await super().quote(names)


def test_an_option_quote_read_at_0905_is_served_from_the_held_quote_without_kite(clock):  # noqa: F811
    """Old code (quiet_since): from 09:00 Friday's quote counted as nothing held, so the read waited for Kite (here
    forever) although no option can trade before the 09:15 F&O open."""
    kite = _BlockingStockKite()
    data = InsightData(kite, ttl=3.0)
    data.engine_ticks = None                                 # REST only: no engine in a unit test

    async def run():
        clock.now = FRI_EVENING
        first = await data.option_quotes(["RELIANCE26OCT1400CE"], wait=0.5)
        kite.block = True
        clock.now, clock.t = MON_PREOPEN, clock.t + 65 * 3600
        try:
            later = await asyncio.wait_for(data.option_quotes(["RELIANCE26OCT1400CE", "RELIANCE26OCTFUT"], wait=60.0),
                                           timeout=0.5)
        except asyncio.TimeoutError:
            later = None
        return first, later

    first, later = asyncio.run(run())
    assert later is not None, "the 09:05 option-quote read waited for Kite"
    assert later["quotes"] == first["quotes"] and later["pending"] == [] and later["source"] == "KITE_CLOSED"
    assert len(kite.quotes) == 1                             # no Kite call before the F&O open
    assert data._optquote_batch([]) == []                    # no fetch picks the held quote up as "not fresh"
    # a futures contract is never an option quote: it keeps its own (pre-open) rule on its own path
    assert [row["tradingsymbol"] for row in later["invalid"]] == ["RELIANCE26OCTFUT"]


def test_an_index_quote_at_0905_still_follows_the_preopen_rule(clock):  # noqa: F811
    """/quotes (NSE stocks and indices, which move from the 09:00 pre-open) keeps quiet_since: a weekend body is not
    held at 09:05 and the reader waits for Kite (bounded)."""
    kite = SlowKite()
    data = InsightData(kite, ttl=3.0)
    data.engine_ticks = None

    async def run():
        clock.now = datetime(2026, 10, 24, 12, 0, tzinfo=IST)   # Saturday: a body after Friday's close
        await data.quotes(["NSE:NIFTY 50"])
        kite.block = True
        clock.now, clock.t = MON_PREOPEN, clock.t + 45 * 3600
        try:
            return await asyncio.wait_for(data.quotes(["NSE:NIFTY 50"], wait=60.0), timeout=0.3)
        except asyncio.TimeoutError:
            return None

    assert quiet_since(MON_PREOPEN) is None and options_quiet_since(MON_PREOPEN) is not None
    assert asyncio.run(run()) is None                        # waited for Kite: the pre-open rule stands
    assert len(kite.calls) == 2
