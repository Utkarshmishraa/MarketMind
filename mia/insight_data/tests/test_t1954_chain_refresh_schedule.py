"""T-1954 / T-1955: a read chain is rebuilt on the Recorder's schedule, never inline by a reader (SIMULATED Kite, fake
clock, no sleeps).

Live 29 Oct: option chain and OI analytics p95 3.8 s (p50 10 ms). The Recorder builds each chain once a minute; a
served build is answered at once only while younger than CHAIN_SERVE_STALE (30 s), so a reader that came 30-60 s after
the minute build (the Desk card reads each symbol every ~60-70 s) waited for a full inline Kite build."""
from __future__ import annotations

import asyncio
from datetime import datetime

from insight_data import chain as chain_mod
from insight_data import snapshots
from insight_data.tests.test_insight_data import NOW
from insight_data.tests.test_t951_insight_chain_queue import setup  # noqa: F401 - the T-951 fixture (clock, kite)

KEY = "chain:NIFTY:"


def test_a_read_45_s_after_the_minute_build_is_served_at_once(setup):  # noqa: F811
    """Old code: the half-minute refresh did not exist and the read 45 s after the build waited for Kite (times out)."""
    clock, kite, data, router = setup

    async def run():
        await data.option_chain("NIFTY", recorded=True)        # the Recorder's minute build
        clock.t += 10
        await router.option_chain("NIFTY")                     # a reader: served, starts no rebuild of its own
        assert kite.option_quote_calls == 1 and KEY not in data._refresh_tasks
        clock.t += 20                                          # the half-minute: the Recorder refreshes the read chain
        assert await data.refresh_read_chains() == [KEY]
        kite.gate = asyncio.Event()                            # Kite is now slow: a waiting read would time out
        clock.t += 15                                          # 45 s after the minute build
        return await asyncio.wait_for(router.option_chain("NIFTY"), 1.0)

    served = asyncio.run(run())
    assert served["cache_age_seconds"] == 15.0                 # the half-minute build, inside the unchanged window
    assert served["cache_age_seconds"] < chain_mod.CHAIN_SERVE_STALE
    assert kite.option_quote_calls == 2                        # minute build + half-minute refresh, no reader build


def test_kite_chain_builds_per_minute_do_not_rise_with_a_reader_every_15_s(setup):  # noqa: F811
    """Old code: each read past the 3 s TTL started its own background rebuild (4 a minute here, plus the Recorder)."""
    clock, kite, data, router = setup

    async def run():
        for _minute in range(3):
            await data.option_chain("NIFTY", recorded=True)
            for second in range(60):
                clock.t += 1
                if second in (12, 27, 42, 57):
                    await asyncio.wait_for(router.option_chain("NIFTY"), 1.0)
                if second == 29:
                    await data.refresh_read_chains()
                await asyncio.sleep(0)
        return kite.option_quote_calls

    assert asyncio.run(run()) == 6                             # 2 a minute: the Recorder's build and its refresh


def test_an_unread_chain_gets_no_half_minute_refresh(setup):  # noqa: F811
    clock, kite, data, router = setup

    async def run():
        await data.option_chain("NIFTY", recorded=True)
        await router.option_chain("NIFTY")
        clock.t += chain_mod.CHAIN_IN_USE + 1                  # nobody read it since
        await data.option_chain("NIFTY", recorded=True)
        clock.t += 30
        return await data.refresh_read_chains(), kite.option_quote_calls

    assert asyncio.run(run()) == ([], 2)                       # only the Recorder's builds


def test_a_missed_half_minute_refresh_is_served_at_once_and_rebuilt_in_the_background(setup):  # noqa: F811
    """T-2392 / T-2397 (live 30 Oct: OI analytics FINNIFTY / MIDCPNIFTY 1.4 s in session): the Recorder's minute pass
    ran past the half-minute and skipped the refresh, so the read 30-90 s after the build waited for an inline Kite
    build. Old code: this read times out on the slow Kite. Now it is served at once (its age and label judged now) and
    starts the ONE background rebuild that replaces the missed refresh."""
    clock, kite, data, router = setup

    async def run():
        await data.option_chain("NIFTY", recorded=True)
        clock.t += chain_mod.CHAIN_SERVE_STALE + 1
        kite.gate = asyncio.Event()                            # Kite is now slow: a waiting read would time out
        served = await asyncio.wait_for(router.option_chain("NIFTY"), 1.0)
        rebuilding = data._refresh_tasks[KEY]
        assert not rebuilding.done()
        await asyncio.wait_for(router.option_chain("NIFTY"), 1.0)   # a second reader joins, starts nothing new
        assert data._refresh_tasks[KEY] is rebuilding
        kite.gate.set()
        await rebuilding
        return served, await router.option_chain("NIFTY")

    served, after = asyncio.run(run())
    assert served["cache_age_seconds"] == chain_mod.CHAIN_SERVE_STALE + 1 and served["served_stale"] is True
    assert after["cache_age_seconds"] == 0.0 and kite.option_quote_calls == 2


def test_a_build_past_the_whole_schedule_window_still_waits(setup):  # noqa: F811
    """Never older than the Recorder's schedule: past RECORD_EVERY + CHAIN_SERVE_STALE the read builds inline."""
    clock, kite, data, router = setup

    async def run():
        await data.option_chain("NIFTY", recorded=True)
        await router.option_chain("NIFTY")
        clock.t += chain_mod.RECORD_EVERY + chain_mod.CHAIN_SERVE_STALE + 1
        return await router.option_chain("NIFTY")

    served = asyncio.run(run())
    assert served["cache_age_seconds"] == 0.0 and kite.option_quote_calls == 2


def test_without_the_recorder_readers_rebuild_as_before(setup):  # noqa: F811
    """No Recorder build in the last minute and a half (Recorder off or stopped): the T-951 reader rebuild applies."""
    clock, kite, data, router = setup

    async def run():
        await data.option_chain("NIFTY", recorded=True)
        clock.t += chain_mod.RECORD_EVERY + chain_mod.CHAIN_SERVE_STALE + 1
        await router.option_chain("NIFTY")                     # past the window: built inline (call 2)
        clock.t += 10
        await router.option_chain("NIFTY")                     # served, and the reader's background rebuild starts
        await data._refresh_tasks[KEY]
        return kite.option_quote_calls

    assert asyncio.run(run()) == 3


def test_a_failed_refresh_is_reported_on_what_is_served(setup):  # noqa: F811
    clock, kite, data, router = setup

    async def run():
        await data.option_chain("NIFTY", recorded=True)
        await router.option_chain("NIFTY")
        kite.fail = True
        clock.t += 29
        await data.refresh_read_chains()                       # never raises
        return await router.option_chain("NIFTY")

    served = asyncio.run(run())
    assert served["refresh_error"] == "KiteError: Kite request failed: ReadTimeout"
    assert served["source"] == chain_mod.SOURCE_STALE


def test_the_recorder_refreshes_at_the_half_minute(monkeypatch):
    calls, slept = [], []

    class Data:
        async def refresh_read_chains(self):
            calls.append(1)
            return [KEY]

    async def sleep(seconds):
        slept.append(seconds)

    recorder = snapshots.Recorder(Data(), None)
    for second, expected in ((5, [KEY]), (40, [])):
        at = NOW.replace(second=second)
        monkeypatch.setattr(snapshots, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None, at=at: at)}))
        assert asyncio.run(recorder.refresh_at_half_minute(sleep)) == expected
    assert slept == [chain_mod.RECORD_EVERY / 2 + 2 - 5] and calls == [1]   # a late minute pass skips the refresh
