"""Ideas router: one idea's review and chart (T-2146: moved out of ideas/router.py build_router unchanged)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from market_contracts.event_kinds import TERMINAL_EVENT_KINDS
from market_observability.step_timing import SERVER_TIMING, StepTimer

from orchestrator import clock as clk
from orchestrator.candles import Candle
from orchestrator.ideas.series import IST, Bar
from orchestrator.option_charts import chart_projection


def _candles(bars: list[Bar], minutes: int, interval: str) -> list[Candle]:
    out = []
    for bar in bars:
        start = bar.ts.astimezone(timezone.utc)
        out.append(Candle(start, start + timedelta(minutes=minutes), bar.open, bar.high, bar.low, bar.close,
                          int(bar.volume), True, interval))
    return out


def chart_levels(idea: dict, use_contract: bool) -> dict:
    """Levels drawn on an idea chart, in the chart's own unit.

    Contract chart: the idea's premium levels (entry, stop at entry, trailing stop, targets).
    Underlying chart of an OPTION idea (T-545, user 9 Oct 2026: 'Underlying chart UNAVAILABLE: Service returned HTTP 500'):
    only underlying-price levels (underlying invalidation, underlying price at entry); premium levels are never drawn on a
    stock/index price axis. Equity idea: entry / stop / first target. A level that is not set yet (watch stage, no targets)
    is left out instead of raising IndexError."""
    events = idea.get("events") or []
    opened = (events[0].get("detail") or {}) if events else {}
    targets = list(idea.get("targets") or [])
    if idea.get("kind") == "OPTION" and not use_contract:
        levels = {}
        if idea.get("underlying_invalidation") is not None:
            levels["underlying_invalidation"] = idea["underlying_invalidation"]
        entry_px = (idea.get("evidence") or {}).get("underlying_price") or idea.get("underlying_price")
        if entry_px is not None:
            levels["underlying_at_entry"] = entry_px
        return levels
    initial_stop = opened.get("stop", idea.get("stop"))
    levels = {k: v for k, v in (("entry", idea.get("entry")), ("stop", initial_stop)) if v is not None}
    if idea.get("stop") is not None and idea.get("stop") != initial_stop:
        levels["trailing_stop" if use_contract else "current_stop"] = idea["stop"]
    if use_contract:
        levels.update({f"target_{n}": t for n, t in enumerate(targets, 1)})
    elif targets:
        levels["target"] = targets[0]
        first = (opened.get("targets") or [None])[0]
        if first is not None and first != targets[0]:
            levels["initial_target"] = first
    return levels


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    service, store_for, find_idea, idea_bars, idea_token = ctx.service, ctx.store_for, ctx.find_idea, ctx.idea_bars, ctx.idea_token
    read_flights = ctx.read_flights

    # T-2247 (live 29 Oct: review p50 2.3 s, all in the service): every review read asked Kite history for the 20 days
    # before now although the review only looks at the bars from the idea's entry on, and the same idea was reviewed
    # again on every call. The read now asks for the window from the entry only, and keeps the computed review for the
    # bar it was computed on (bars only change when a new bar closes); an idea closed on an earlier day is final.
    review_memo: dict[tuple, dict] = {}
    REVIEW_MEMO_MAX = 128
    # T-2267 (live 29 Oct in session: review p50 2.3 s, its one history read queued on the shared 2/s history limiter
    # behind the ideas passes): the review first takes the bars the ideas passes already hold for that instrument
    # (BarCache.held: the same series, the same bar path), so a cached review makes no Kite call and the one queue
    # stays the only way to Kite. Up to this many newest closed bars may still be missing (shown as "bars as of HH:MM");
    # more than that, or nothing cached, reads history once as before. Display-only performance knob (UNCALIBRATED).
    REVIEW_CACHE_MAX_LAG_BARS = 2

    def review_key(idea: dict, minutes: int, now: datetime) -> tuple:
        events = idea.get("events") or []
        last = events[-1] if events else {}
        closed_day = None
        for event in events:
            if event.get("type") in TERMINAL_EVENT_KINDS or (str(event.get("type", "")).startswith("TARGET_")
                                                            and (event.get("detail") or {}).get("final")):
                try:
                    closed_day = datetime.fromisoformat(event["at"]).astimezone(IST).date()
                except (KeyError, TypeError, ValueError):
                    closed_day = None
        final = closed_day is not None and closed_day < now.astimezone(IST).date()
        bucket = "final" if final else int(now.timestamp() // (minutes * 60))
        return (idea.get("idea_id"), len(events), last.get("at"), last.get("type"), bucket)

    @router.get("/api/orchestrator/ideas/{idea_id}/review")
    async def idea_review(idea_id: str, response: Response, mode: str = "live", narrative: bool = False):
        from orchestrator.ideas.review import review_idea, review_prompt
        steps = StepTimer()
        # the stored idea is a SQLite read: off the event loop (T-530), as the list reads already are
        idea = await asyncio.to_thread(find_idea, store_for(mode), idea_id)
        steps.lap("idea")
        option = idea["kind"] == "OPTION"
        minutes = 5 if option else 15
        key = review_key(idea, minutes, datetime.now(timezone.utc))
        kept = review_memo.get(key)
        if kept is not None:
            review = dict(kept)
        else:
            async def build() -> dict:
                try:
                    since = datetime.fromisoformat(idea["entry_at"]) - timedelta(minutes=minutes)
                except (KeyError, TypeError, ValueError):
                    since = None
                interval = "5m" if option else "15m"
                held = (service.cache.held(await idea_token(idea, option), interval, since, clk.now())
                        if since is not None else None)
                if held is not None and held[2] <= REVIEW_CACHE_MAX_LAG_BARS:
                    bars, as_of, missing = held
                    bar_minutes = minutes
                    steps.lap("cached_bars")
                else:
                    bars, bar_minutes, _ = await idea_bars(idea, mode, option, interval, since)
                    as_of, missing = None, 0
                    steps.lap("bars")
                built = review_idea(idea, bars, bar_minutes)
                built["mode"] = mode.upper()
                if missing:
                    # honest data: the newest closed bar(s) are not in the pass's cache yet; never kept in the memo,
                    # so the next read takes them once the pass has them
                    stamp = clk.ist_hhmm(as_of)
                    built["bars_as_of"] = stamp
                    built["flags"] = [*built.get("flags", []), f"Bars as of {stamp} IST: the {missing} newest "
                                      f"closed bar{'s are' if missing > 1 else ' is'} not in yet."]
                    return built
                if len(review_memo) >= REVIEW_MEMO_MAX:
                    review_memo.pop(next(iter(review_memo)))
                review_memo[key] = dict(built)
                return built
            # T-2097 follow-up (live 29 Oct: review p50 2.3 s; its Kite history read queues on the shared history
            # limiter behind the engine's pass): the same review asked for again while it is being built (the Desk's
            # case file and its card open together) waits for that one build instead of a second history read
            review = dict(await read_flights.run(("review", mode, key), build))
        steps.lap("review")
        response.headers[SERVER_TIMING] = steps.header()
        if narrative:
            # T-178: AIAD's grounded Q&A over this idea and its computed review (every figure checked).
            from orchestrator.aiad_text import AiadUnavailable, answer
            from orchestrator.explain import idea_evidence
            try:
                out = await answer("Explain this idea: why it was opened, what happened to it since, and what the "
                                   "computed review shows. Use plain words.", idea_evidence(idea, review), "idea_review")
                review["narrative"] = out["answer"]
                review["narrative_model"] = f"{out['provider']['label']}; answers only from this idea's evidence"   # S8
                review["narrative_provider"] = out["provider"]
                review["narrative_checks"] = out["checks"]
            except AiadUnavailable as exc:
                review["narrative_error"] = f"AI explanation unavailable (AIAD): {exc}"
        return review

    @router.get("/api/orchestrator/ideas/{idea_id}/chart")
    async def idea_chart(idea_id: str, mode: str = "live", instrument: str = "auto",
                         timeframe: str = Query(default="15m", pattern="^(5m|15m|60m|day)$")):
        idea = find_idea(store_for(mode), idea_id)
        use_contract = idea["kind"] == "OPTION" and instrument in {"auto", "contract"}
        contract = idea.get("contract") or {}
        if use_contract:
            identity = {**contract, "provider_symbol": f"NFO:{contract['tradingsymbol']}", "kind": "OPTION_CONTRACT"}
        else:
            identity = {"underlying": idea["symbol"], "provider_symbol": f"NSE:{idea['symbol']}",
                        "tradingsymbol": idea["symbol"], "kind": "EQUITY"}
        bars, minutes, timeframe = await idea_bars(idea, mode, use_contract, timeframe)
        candles = _candles(bars[-400:], minutes, timeframe)
        if not candles:
            raise HTTPException(503, "No closed candles available")
        levels = chart_levels(idea, use_contract)
        if use_contract:
            opened = idea["events"][0]["detail"] if idea["events"] else {}
            identity.update(entry=idea["entry"], option_stop=opened.get("stop", idea["stop"]),
                            underlying_invalidation=idea.get("underlying_invalidation"))
        projection = await asyncio.to_thread(chart_projection, candles, identity, timeframe)
        projection["premium_levels" if use_contract else "price_levels"] = levels
        projection["price_axis"] = "OPTION_PREMIUM" if use_contract else "UNDERLYING_PRICE"
        projection["idea_id"], projection["mode"] = idea_id, mode.upper()
        projection["markers"] = [{"time": int(datetime.fromisoformat(e["at"]).timestamp()) - minutes * 60,
                                  "type": e["type"], "price": e["price"]} for e in idea["events"]]
        projection["warnings"] = [w for w in projection["warnings"] if "NIFTY" not in w] + [
            "Lines show this idea's own levels; the identity header names the exact instrument on this chart."]
        return projection
