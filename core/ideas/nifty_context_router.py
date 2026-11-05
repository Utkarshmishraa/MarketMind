"""GET /api/ideas/nifty-context (T-409 / U1): the NIFTY market-context card, READ-ONLY.

The latest recorded NIFTY context (T-2144: ideas/nifty_context_source.py, storage nifty_contexts), the Insight OI levels (Kite-derived, labelled) and the
staged NIFTY ideas open today with a context label. It never approves, ranks, gates, alerts or orders anything.
"""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request

from ideas import clock as clk
from ideas import nifty_context
from ideas.http_perf import IDEAS_CHANGE_TYPES, READ_REVALIDATE_SECONDS, read_versions
from ideas.read_flights import KeptAnswers

# T-1978 / T-2411 (perf sweep 30 Oct: 0.55-1.0 s in the session, ~60 ms alone): every read decoded the latest context
# and scanned the idea store twice (today's ideas and every ACTIVE one, 200 each) although they change only with a new
# context or an idea write. Those store inputs are now kept (read_flights.KeptAnswers): a new context or an idea /
# inbox change hint, or a new IST day, is read again while the read waits; any other write (the database file moved) is
# served from the kept inputs for at most READ_REVALIDATE_SECONDS while one background read replaces them. The card
# itself (labels, staleness against `now`, the Insight levels) is still assembled on every read.
CHANGE_TYPES = (*IDEAS_CHANGE_TYPES, "nifty_context_recorded")


def build_router(repo, idea_store, settings, market_context_service=None) -> APIRouter:
    api = APIRouter()
    kept = KeptAnswers(lambda: clk.monotonic(), READ_REVALIDATE_SECONDS, READ_REVALIDATE_SECONDS, 2)

    def store_inputs(today: str) -> tuple[dict | None, list[dict]]:
        context = repo.latest_nifty_context()
        ideas: list[dict] = []
        if idea_store is not None:
            todays = idea_store.ideas(session=today, events="none", limit=200)
            carried = idea_store.ideas(status="ACTIVE", events="none", limit=200)
            seen: set[str] = set()
            for idea in [*todays, *carried]:
                if idea.get("idea_id") not in seen:
                    seen.add(idea.get("idea_id"))
                    ideas.append(idea)
        return context, ideas

    if market_context_service is None:
        from ideas.market_context import shared_context   # T-966: the one process-wide cache (plan, watch, card)
        market_context_service = shared_context()

    @api.get("/api/ideas/nifty-context")
    async def nifty_context_card(request: Request) -> dict[str, Any]:
        now = clk.now()   # the process clock seam (replay / sandbox time), not the wall clock
        today = now.astimezone(nifty_context.IST).date().isoformat()
        versions = read_versions(request, getattr(idea_store, "change_bus", None), CHANGE_TYPES)

        async def build():
            return await asyncio.to_thread(store_inputs, today)
        if versions is None:
            context, ideas = await build()
        else:
            _how, (context, ideas) = await kept.read("card", (versions[0], today), versions[1], build)
        try:
            # T-2840 (NIFTY context read p95 566 ms, 4 Nov; probe 603-744 ms): once the cached Insight answer was older
            # than serve_while_refreshing_seconds (a quiet spell without readers, or no good answer off-market), the
            # card waited for a fresh Insight read (index, chain, analytics) in the request. The card is information
            # only and labels the answer's age: once this process has any answer it is served at once with ONE
            # background refresh (market_context.get wait=False); only the very first read waits.
            insight = await market_context_service.get(
                "NIFTY", wait=not market_context_service.answered("NIFTY"))
        except Exception:   # noqa: BLE001 - information only; a failed read is shown as unavailable
            insight = {"available": False, "reason": "INSIGHT_UNREACHABLE"}
        return nifty_context.assemble(context, ideas, insight, now,
                                      stale_after_seconds=float(getattr(settings, "freshness_seconds", 60)))

    return api
