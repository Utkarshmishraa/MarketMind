"""GET /api/ideas/premarket-plan: "Today's game plan" (T-337). Read model only: it re-uses in-process helpers and the
loopback engine / Insight clients the Orchestrator already has, never calls Kite and never approves, alerts or orders.
Contract: docs/designs/T-337-premarket-plan.md."""
from __future__ import annotations

import asyncio
import os
import time
from datetime import timedelta

import yaml

from config_cache import load_yaml
from fastapi import APIRouter

from ideas import clock as clk
from ideas import premarket_plan as pp
from ideas.session import IST

OUTCOMES_CACHE_S = 120.0   # T-1194: how long one session-outcomes report serves the plan (operational, not a market rule)
# T-1677 (24 Oct: the Dashboard's first plan read after a quiet spell took 0.8-1.7 s): a plan older than 120 s was
# rebuilt while the read waited (14 sources, two session-outcome builds). Up to PLAN_SERVE_STALE_S old it is served at
# once with ``rebuilding: true`` and its own ``as_of`` (the page marks it stale) while one background build replaces it.
PLAN_SERVE_STALE_S = 1800.0


def jobs_written_stamp(trading_db) -> tuple:
    """The version of the jobs-written file the plan reads (the paper ledger: Tomorrow's watchlist), main file and
    -wal (premarket_plan.PremarketPlanService ``stamp``)."""
    from ideas.paper_ledger import ledger_path
    from ideas.read_flights import sqlite_stamp
    return sqlite_stamp(ledger_path(trading_db))


def _yaml(path) -> dict:
    try:
        data = load_yaml(path) or {}   # T-1515: parsed once per file content
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def build_router(repo, idea_store, picks_service, ban_list, manager, config, market_context=None) -> APIRouter:
    from ideas import ban_list as ban_mod, session_mode, session_outcomes, market_context as mc_mod
    from shared.contracts import option_facts
    from ideas.alert_budget import ALERTS_CONFIG
    from ideas.ideas import risk_gate
    from ideas.risk_budget_router import current_budget as _budget
    from ideas.session_outcomes_router import _costs

    mctx = market_context or mc_mod.shared_context()   # T-966: the one process-wide cache the NIFTY card and watch panel read too
    from ideas.loopback_url import market_data_url, require_loopback
    engine_base = lambda: require_loopback(os.environ.get("SIGNAL_ENGINE_URL"), "http://127.0.0.1:8005", "SIGNAL_ENGINE_URL")  # noqa: E731

    async def contexts():   # T-1648: never waits on Insight (the newest answer, or NOT_READ_YET and one background refresh)
        got = await asyncio.gather(*(mctx.get(s, wait=False) for s in pp.INDICES))
        return dict(zip(pp.INDICES, got))

    from ideas.loopback_url import service_client, within

    async def get(url: str):   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(3.0) as client:
            return await client.get(url)

    async def scanner():
        reply = await within(get(f"{engine_base()}/scanner"), 3.0)
        return reply.json() if reply.status_code == 200 else None

    async def picks():
        return await picks_service.view()   # T-948: the read never saves the picks board

    async def indices():
        return await manager.fetch_kite_indices()   # Insight data service (:8004) over loopback, not Kite

    async def budget():
        return (await _budget())[1]

    async def mode():
        return session_mode.mode()

    async def kite_state():
        base = market_data_url(str(getattr(config, "insight_data_url", "") or "") or None)
        reply = await within(get(f"{base}/health"), 3.0)
        if reply.status_code >= 400:
            return None
        body = reply.json()   # T-826: the token state and when today's session was saved (morning-flush warning)
        return {"state": body.get("kite_token_state"), "login": body.get("kite_login_timing")}

    async def go_no_go():
        return await asyncio.to_thread(pp.read_go_no_go)

    async def regime():
        snap = await asyncio.to_thread(repo.latest_regime_snapshot, "NIFTY")
        if not snap:
            return {"snapshot": None, "captured_at": None}
        from ideas import market_status
        return {"snapshot": snap, "captured_at": await asyncio.to_thread(market_status.captured_at, repo, "regime", "NIFTY")}

    async def ban():
        today = clk.now(IST).date()
        # user 9 Oct 2026: today's list missing -> the previous trading day's list, labelled (ideas/ban_gate.py)
        from ideas.ideas import ban_gate
        status = await asyncio.to_thread(ban_gate.status, ban_list, today)
        if not status or not status["loaded"]:
            return {"symbols": None, "note": "today's F&O ban list has not been loaded (status unknown, not 'no bans')"}
        return {"symbols": sorted(status["symbols"]), "label": status.get("label")}

    async def outcomes():
        import shared.session
        now = clk.now(IST)
        # G7 #25: "today" for the evening recap is the last completed session (Friday all weekend: quiet_since), and the
        # previous session is the one schedule walk (shared.session.previous_session; a served Muhurat counts)
        quiet = shared.session.quiet_since(now)
        today = quiet.astimezone(IST).date() if quiet is not None else now.date()
        day = shared.session.previous_session(now.date())
        costs = _costs()
        body, today_body = await asyncio.gather(session_report(day, costs), session_report(today, costs))
        return {"body": body, "date": day, "today_body": today_body, "today_date": today}

    # T-1194: the Desk polls this plan every 60 s and the plan is rebuilt after 15 s, so every poll built yesterday's and
    # today's session outcomes again (and a source timeout left the thread running while the next poll started another).
    # One build per session at a time; its report is reused for OUTCOMES_CACHE_S.
    reports: dict = {}       # session -> (monotonic time, report)
    running: dict = {}       # session -> the build in flight

    async def session_report(day, costs):
        hit = reports.get(day)
        if hit and time.monotonic() - hit[0] < OUTCOMES_CACHE_S:
            return hit[1]
        task = running.get(day)
        if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
            task = asyncio.ensure_future(asyncio.to_thread(session_outcomes.build, idea_store, day, costs, 500))
            running[day] = task

            def keep(done, day=day):
                if not done.cancelled() and done.exception() is None:
                    reports[day] = (time.monotonic(), done.result())
                    for old in [d for d in reports if d < day - timedelta(days=10)]:
                        reports.pop(old, None)
            task.add_done_callback(keep)
        return await asyncio.shield(task)   # a timed-out read never starts a second build of the same session

    async def static():
        risk, _ = risk_gate.load_config()
        from ideas.ideas.event_check import read_day_store
        now = clk.now(IST)
        # T-2684: the market event downloads (Kite-listed expiries, NSE results / board meetings, RBI) for the Events card
        rows, why = await asyncio.to_thread(read_day_store, now.date(), now)
        return {"risk": risk, "alerts": _yaml(ALERTS_CONFIG), "events": option_facts.load_events(), "holidays": option_facts.holidays(),
                "store_events": rows, "store_events_reason": why}

    async def daily():   # T-772: the stored closed daily candles of the indices (no network, no Kite call)
        return {s: await asyncio.to_thread(idea_store.daily_bars, name) for s, name in pp.DAILY_SYMBOLS.items()}

    async def index_plans():   # T-1448: the day's NIFTY plan by its event id (never the paged inbox feed)
        return await asyncio.to_thread(pp.read_index_plans, idea_store.inbox, clk.now(IST).date())

    async def watchlist():   # T-2771: Tomorrow's watchlist (the paper-ledger file, read only)
        from ideas import tomorrow_watchlist_read
        return await asyncio.to_thread(tomorrow_watchlist_read.read_rows, idea_store.database_path,
                                       idea_store.daily_bars_since)

    async def held_overnight():   # T-3167: the open ideas the plan's block reads for those held to the next open
        return await asyncio.to_thread(idea_store.own_levels_open)

    service = pp.PremarketPlanService({"watchlist": watchlist, "held_overnight": held_overnight, "contexts": contexts, "index_plans": index_plans, "daily": daily, "scanner": scanner, "picks": picks, "indices": indices, "budget": budget,
                                      "mode": mode, "kite_state": kite_state, "go_no_go": go_no_go, "regime": regime, "ban": ban,
                                      "outcomes": outcomes, "static": static},
                                     serve_while_rebuilding_seconds=PLAN_SERVE_STALE_S,   # T-966 / T-1677
                                     stamp=lambda: jobs_written_stamp(idea_store.database_path))
    router = APIRouter()

    @router.get("/api/ideas/premarket-plan")
    async def premarket_plan():
        return await service.plan()

    return router
