"""T-1679: the watch catalogue read never waits for the hourly instrument-list reload or the daily membership fetch.

Perf probe 24 Oct: /api/orchestrator/watch/catalogue 989-1327 ms. Root cause: past its 1 h TTL the catalogue reader
waited for both Kite instrument lists through Insight (~3.5 MB NFO) and their parse, and once a day the membership read
waited for niftyindices.com (up to 8 s). Kite publishes one instrument list per IST day, so today's rows (and a stored
membership, labelled STALE) answer at once while ONE background reload runs. Mock transports, manual clock, no network."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from orchestrator import clock as clk
from orchestrator.storage import Repository
from orchestrator.tests.test_universe import CSV
from orchestrator.universe import IndexUniverse
from orchestrator.watch_market import WatchMarket

START = datetime(2026, 10, 26, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


def _rows(exchange):
    if exchange == 'NSE':
        return [{"instrument_token": "10", "tradingsymbol": "NIFTY 50", "name": "NIFTY 50", "expiry": "", "strike": "0",
                 "lot_size": "1", "instrument_type": "EQ", "segment": "INDICES", "exchange": "NSE"}]
    return [{"instrument_token": "11", "tradingsymbol": "NIFTY26O27C", "name": "NIFTY", "expiry": "2099-10-27",
             "strike": "24000", "lot_size": "65", "instrument_type": "CE", "segment": "NFO-OPT", "exchange": "NFO"}]


class SlowInsight:
    def __init__(self):
        self.calls, self.gate = 0, None

    async def handler(self, request):
        self.calls += 1
        if self.gate is not None:
            await self.gate.wait()
        exchange = 'NSE' if request.url.path.endswith('NSE') else 'NFO'
        return httpx.Response(200, json={"provider": "KITE", "exchange": exchange, "instruments": _rows(exchange)})


def test_past_the_hour_today_s_rows_answer_at_once_and_one_reload_runs():
    """Old code: the read past the hour waited for the reload (here blocked, so wait_for timed out)."""
    insight, manual = SlowInsight(), clk.ManualClock(START)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(insight.handler)) as client:
            market = WatchMarket(SimpleNamespace(client=client))
            first = await market.catalogue()
            insight.gate = asyncio.Event()                     # Insight is now slow
            manual.advance(3601)
            served = await asyncio.wait_for(market.catalogue(), 0.5)
            again = await asyncio.wait_for(market.catalogue(), 0.5)
            started = insight.calls
            insight.gate.set()
            await market.reload_task
            return first, served, again, started, market

    with clk.use(manual):
        first, served, again, started, market = asyncio.run(run())
    assert served is first and again is first                  # today's rows, at once
    assert started == 3                                        # 2 for the first load + ONE background reload began
    assert insight.calls == 4 and market.loaded_at == 3601     # the reload finished and replaced them


def test_rows_from_another_day_still_wait_for_the_reload():
    insight, manual = SlowInsight(), clk.ManualClock(START)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(insight.handler)) as client:
            market = WatchMarket(SimpleNamespace(client=client))
            await market.catalogue()
            insight.gate = asyncio.Event()
            manual.advance(86400)                              # the next IST day: yesterday's list is not served
            try:
                await asyncio.wait_for(market.catalogue(), 0.3)
            except asyncio.TimeoutError:
                return "waited"
            return "served"

    with clk.use(manual):
        assert asyncio.run(run()) == "waited"


@pytest.mark.asyncio
async def test_a_day_old_membership_answers_at_once_as_stale_while_one_fetch_runs(tmp_path):
    """Old code: the read waited for niftyindices.com (blocked here, so wait_for timed out)."""
    repo = Repository(tmp_path / 'universe.db')
    gate, calls = asyncio.Event(), []

    async def respond(request):
        calls.append(request)
        await gate.wait()
        return httpx.Response(200, text=CSV)

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=CSV))) as client:
        stored = await IndexUniverse(client, repo).snapshot()
    old = {**stored, 'fetched_at': (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()}
    with repo.connect() as conn:
        conn.execute('DELETE FROM index_membership_snapshots')
        conn.execute('INSERT INTO index_membership_snapshots VALUES (?,?,?)', (old['version'], old['fetched_at'], json.dumps(old)))
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        universe = IndexUniverse(client, repo)
        served = await asyncio.wait_for(universe.snapshot(), 0.5)
        await asyncio.wait_for(universe.snapshot(), 0.5)
        await asyncio.sleep(0)
        gate.set()
        await universe.refresh_task
        fresh = await universe.snapshot()
    assert served['quality'] == 'STALE' and served['live_alert_eligible'] is False and len(served['members']) == 50
    assert len(calls) == 1                                     # one background fetch, not one per reader
    assert fresh['quality'] == 'FRESH'
