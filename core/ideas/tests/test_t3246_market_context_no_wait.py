"""T-3246 (T-2930 8 Nov: the Desk's NIFTY context read waited 0.4-3.4 s on market-data in session).

GET /api/ideas/market-context awaited a fresh market-data read whenever its kept answer was past the serve-while-
refreshing window (or the refresh had failed): every such read waited. Now, once the process holds an answer for the
symbol, the read is answered at once with that answer, labelled "refreshing" with its age, while ONE background read
refreshes it (as T-1974 / T-2194 do for the chain and quotes). The first read (nothing held) still waits. No timing:
the refresh returns a different answer, so a read that waited would carry it. SIMULATED answers; no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from ideas import clock as clk
from ideas import market_context as mc


class Counted(mc.MarketContext):
    def __init__(self):
        super().__init__(cfg=mc.load_config(), client_factory=lambda t: None)
        self.calls = 0

    async def _fetch(self, symbol: str) -> dict:
        self.calls += 1
        return {"symbol": symbol, "available": True, "read": self.calls}


def handler(svc):
    route = next(r for r in mc.router(svc).routes if r.path == "/api/ideas/market-context")
    return lambda: route.endpoint(symbol="nifty", side=None, action="BUY", strike=None)


def test_a_kept_answer_is_served_at_once_with_its_age_and_refreshed_once():
    svc = Counted()
    read = handler(svc)
    manual = clk.ManualClock(datetime(2026, 11, 9, 4, 30, tzinfo=timezone.utc))   # 10:00 IST, Monday

    async def run():
        first = await read()                      # nothing held: this read waits for market-data
        assert first["read"] == 1 and svc.calls == 1
        manual.advance(float(svc.cfg["serve_while_refreshing_seconds"]) + 60)
        kept = await read()
        # old code: waited for the second read and answered it ("read" 2, no "refreshing")
        assert kept["read"] == 1 and kept["refreshing"] is True and kept["cache_age_seconds"] >= 180, kept
        assert kept["information_only"] is True
        again = await read()                      # a second reader joins the same refresh, never starts another
        assert again["read"] == 1
        await asyncio.gather(*[t for t in svc._refreshing.values() if not t.done()])
        assert svc.calls == 2
        fresh = await read()                      # the refresh landed: served fresh, no new read
        assert fresh["read"] == 2 and not fresh.get("refreshing") and svc.calls == 2
    with clk.use(manual):
        asyncio.run(run())
