"""19 Nov 2026, the 09:15 open after a 09:04 market-data restart (history cache cold): ideas' quote reads timed out
while ~100 history reads a minute ran. Question from the incident: do quote reads share a queue, a worker pool or the
Kite limiter with history reads inside market-data?

They do not (T-951: one queue per Kite endpoint family; kite_limits.yaml: one budget per family), and the live log of
that minute agrees (/api/market/quotes p50 11-28 ms, max 310 ms beside 113-124 history reads a minute). The reads that
timed out were ideas' reads of the collector. T-951's test covers a waiting QUOTE not holding history back; this is the
incident's direction: any number of history reads waiting for the historical slot never hold a quote read back, and
only ONE of them at a time is inside the shared limiter (each wait there occupies a worker thread of the default pool,
the same pool the quote's own slot grant runs on). SIMULATED Kite, no network, no sleeps.
"""
from __future__ import annotations

import asyncio
from datetime import datetime

import httpx

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import KiteClient

HISTORY_READS = 100


def test_a_quote_is_answered_while_a_hundred_history_reads_wait_for_their_slot(tmp_path, monkeypatch):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("SIMULATED-key", "SIMULATED-token"))
    inside = {"historical": 0, "peak": 0}
    granted: list[str] = []

    async def run():
        history_may_go = asyncio.Event()

        async def acquire(family, account=None):
            if family == "historical":
                inside["historical"] += 1
                inside["peak"] = max(inside["peak"], inside["historical"])
                try:
                    await history_may_go.wait()          # the historical budget is busy for the whole test
                finally:
                    inside["historical"] -= 1
            granted.append(family)
        monkeypatch.setattr(kite_limiter, "acquire", acquire)

        def handler(request: httpx.Request):
            if "/instruments/historical/" in request.url.path:
                return httpx.Response(200, json={"status": "success", "data": {"candles": [
                    ["2026-11-18T09:15:00+0530", 1, 1, 1, 1, 0]]}})
            return httpx.Response(200, json={"status": "success", "data": {"NSE:INDIA VIX": {"last_price": 11.0}}})
        kite = KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        day = (datetime(2026, 11, 18, 9, 15), datetime(2026, 11, 18, 10, 0))
        history = [asyncio.ensure_future(kite.historical(1000 + n, "5minute", *day)) for n in range(HISTORY_READS)]
        for _ in range(20):
            await asyncio.sleep(0)                       # every history read is now queued for the historical slot
        quotes = await asyncio.wait_for(kite.quote(["NSE:INDIA VIX"]), 2.0)
        waiting = sum(1 for task in history if not task.done())
        history_may_go.set()
        await asyncio.wait_for(asyncio.gather(*history), 10.0)
        return quotes, waiting

    quotes, waiting = asyncio.run(run())
    assert quotes == {"NSE:INDIA VIX": {"last_price": 11.0}}
    assert waiting == HISTORY_READS                      # the quote was answered while every history read still waited
    assert granted[0] == "quote" and granted.count("historical") == HISTORY_READS
    assert inside["peak"] == 1                           # one history read at a time inside the shared limiter
