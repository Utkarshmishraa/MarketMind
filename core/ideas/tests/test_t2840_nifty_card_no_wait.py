"""T-2840 (NIFTY context read p95 566 ms on 4 Nov; perf probe 603-744 ms): GET /api/ideas/nifty-context waited for a
fresh Insight read whenever the shared market context's NIFTY answer was older than serve_while_refreshing_seconds
(market_context.get with wait=True: a quiet spell without readers, or no good answer off-market), although the card is
information only and labels the answer's age. Now, once this process has an answer, the card gets it at once and ONE
background refresh starts; only the first read waits. Manual clock, mocked Insight held by the test; no network."""
from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI

from ideas import clock as clk
from ideas.nifty_context_router import build_router
from ideas.tests.test_market_context import CFG, insight, service
from ideas.tests.test_runtime import make_settings


class Repo:
    def latest_nifty_context(self):
        return None


def test_the_card_never_waits_for_insight_once_it_has_an_answer(tmp_path):
    seen: list[str] = []
    plain = insight(requests=seen)
    gate: dict = {"open": None}

    async def handler(request):
        if gate["open"] is not None:
            await gate["open"].wait()
        return plain(request)

    cfg = copy.deepcopy(CFG)
    cfg.update(cache_seconds=0.3, serve_while_refreshing_seconds=1.0)
    clock = clk.ManualClock(datetime.now(timezone.utc))

    async def scenario():
        svc = service(handler, cfg)
        app = FastAPI()
        app.include_router(build_router(Repo(), None, make_settings(tmp_path / "r.db"), svc))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            first = (await client.get("/api/ideas/nifty-context")).json()   # the first read waits for Insight
            assert first["insight"]["available"] is True
            clock.advance(1.5)                       # past the serve-while-refreshing window
            gate["open"] = asyncio.Event()           # Insight now answers only when released
            card = await asyncio.wait_for(client.get("/api/ideas/nifty-context"), timeout=5)   # old: waited (hang)
            assert card.json()["insight"]["available"] is True                  # the kept answer, with its age
            assert not svc._refreshing["NIFTY"].done()                         # answered while Insight is held
            gate["open"].set()
            await svc._refreshing["NIFTY"]           # the one background refresh lands
            assert sum("/api/market/option-context/" in u for u in seen) == 2

    with clk.use(clock):
        asyncio.run(scenario())
