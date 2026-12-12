"""GET /api/ideas/premarket-plan: "Today's game plan" (T-337). Read model only: it re-uses in-process helpers and the
loopback engine / Insight clients the Orchestrator already has, never calls Kite and never approves, alerts or orders.
Contract: docs/designs/T-337-premarket-plan.md."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import timedelta

import yaml

from config_cache import load_yaml
from fastapi import APIRouter
from shared import collector_state

from ideas import clock as clk
from ideas import premarket_plan as pp
from ideas.session import IST

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

OUTCOMES_CACHE_S = 120.0   # T-1194: how long one session-outcomes report serves the plan (operational, not a market rule)
# T-1677 (24 Oct: the Dashboard's first plan read after a quiet spell took 0.8-1.7 s): a plan older than 120 s was
# rebuilt while the read waited (14 sources, two session-outcome builds). Up to PLAN_SERVE_STALE_S old it is served at
# once with ``rebuilding: true`` and its own ``as_of`` (the page marks it stale) while one background build replaces it.
PLAN_SERVE_STALE_S = 1800.0
WATCHLIST_LIVE_CACHE_S = 5.0   # owner 7 Nov: every tab's live read of the watchlist shares one answer this long (load control)
# T-4038 (perf capture 17 Nov: watchlist-live 1.0 s under a lock, 32-47 browser reads per 15 min; the page polls slower than the
# 5 s cache, so nearly every read rebuilt and waited for the quote batch): an answer up to this old is served at once while ONE
# background read replaces it; an older one is rebuilt while the read waits. Display only (research cards), UNCALIBRATED.
WATCHLIST_LIVE_STALE_S = 30.0
CROSSING_RETRY_S = 60.0        # how soon one crossed level's minute is asked for again (the stream's bars close each minute)
QUOTE_DEADLINE_S = 3.0         # the live read's wait for the quote batch; past it the card says there is no quote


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



def _watchlist_statuses(store, session: str, picks: list[dict]) -> dict[tuple[str, str], dict]:
    """The current option-lane outcome for each watched stock and side; words only, from its stored decision log."""
    symbols = sorted({str(p.get("symbol") or "") for p in picks if p.get("symbol")})
    if not symbols:
        return {}
    try:
        marks = ",".join("?" for _ in symbols)
        with store.connect() as conn:
            rows = conn.execute("SELECT symbol, side, state, failed_check, words, event_id FROM option_lane_log "
                                f"WHERE mode=? AND session=? AND source='watchlist' AND symbol IN ({marks}) ORDER BY id DESC",
                                (store.mode, session, *symbols)).fetchall()
    except Exception as exc:  # noqa: BLE001 - this is a read-only label; missing history never changes a decision
        _log.warning("watchlist_status_unreadable error=%s", type(exc).__name__)
        return {}
    from ideas.ideas.option_lane.paper import PAPER_CHECK
    out = {}
    for row in rows:
        key = (str(row["symbol"]), str(row["side"]))
        if key in out:
            continue
        if row["state"] == "ALERTED":
            out[key] = {"word": "Triggered", "reason": "Notice recorded" if row["event_id"] else "Alert recorded"}
        elif row["state"] == "REFUSED" and row["failed_check"] == PAPER_CHECK:
            out[key] = {"word": "On paper", "reason": str(row["words"] or "Being measured before it alerts")}
        elif row["state"] == "REFUSED":
            out[key] = {"word": "Refused", "reason": str(row["words"] or "Reason not recorded")}
        elif row["state"] == "MISSED":
            out[key] = {"word": "Not triggered", "reason": "The level was not reached"}
    return out


def _fallback_watchlist_status(live: dict) -> dict:
    """Describe only the live read's known level state when no lane decision is recorded."""
    if live.get("state") == "UNVERIFIED":
        return {"word": "Not known", "reason": "The market session is not confirmed"}
    if any(str(t.get("state") or "").startswith("crossed") for t in live.get("triggers") or []):
        return {"word": "Triggered", "reason": "Level reached; notice status not recorded"}
    if live.get("state") == "CLOSED":
        return {"word": "Not triggered", "reason": "The level was not reached in that session"}
    return {"word": "Watching", "reason": ""}


async def _watchlist_articles(picks: list[dict]) -> dict[str, list[dict]]:
    """Read the AI service's stored Drishti articles once for the picked names; it never fetches news itself."""
    from ideas import news_sentiment
    symbols = sorted({str(p.get("symbol") or "") for p in picks if p.get("symbol")})
    cfg = news_sentiment.settings()
    if not symbols or not cfg:
        return {}
    try:
        held = await news_sentiment.reads(cfg, symbols)
    except Exception as exc:  # noqa: BLE001 - advisory only: news never blocks the live price read
        _log.warning("watchlist_news_unreadable error=%s", type(exc).__name__)
        return {}
    return {symbol: list(((held.get(symbol) or {}).get("read") or {}).get("articles") or []) for symbol in symbols}

def build_router(repo, idea_store, picks_service, ban_list, manager, config, market_context=None) -> APIRouter:
    from ideas import ban_list as ban_mod, session_mode, session_outcomes, market_context as mc_mod
    from shared.contracts import option_facts
    from ideas.alert_budget import ALERTS_CONFIG
    from shared.contracts import risk_rules
    from ideas.risk_budget_router import current_budget as _budget
    from ideas.session_outcomes_inputs import outcome_costs as _costs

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
        if collector_state.resting(clk.now(IST), reader="ideas.premarket_scanner"):
            return None              # T-3475: the collector rests for the night: no request (the plan says unread)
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
        risk, _ = risk_rules.load_config()
        from ideas.ideas.event_check import read_day_store
        now = clk.now(IST)
        # T-2684: the market event downloads (Kite-listed expiries, NSE results / board meetings, RBI) for the Events card
        rows, why = await asyncio.to_thread(read_day_store, now.date(), now)
        return {"risk": risk, "alerts": _yaml(ALERTS_CONFIG), "events": option_facts.load_events(), "holidays": option_facts.holidays(),
                "store_events": rows, "store_events_reason": why}

    async def daily():   # T-772: the stored closed daily candles of the indices (no network, no Kite call)
        return {s: await asyncio.to_thread(idea_store.daily_bars, name) for s, name in pp.DAILY_SYMBOLS.items()}

    async def watchlist():   # T-2771: Tomorrow's watchlist (the paper-ledger file, read only)
        from ideas import tomorrow_watchlist_read
        return await asyncio.to_thread(tomorrow_watchlist_read.read_rows, idea_store.database_path,
                                       idea_store.daily_bars_since)

    async def held_overnight():   # T-3167: the open ideas the plan's block reads for those held to the next open
        rows = await asyncio.to_thread(idea_store.own_levels_open)
        if not rows:
            return rows
        # T-4276: only what the owner holds (the trades service's open positions), never a live idea that holds to the open
        from ideas.risk_budget_router import fetch_positions
        from shared.contracts import trades_client
        body, _why = await fetch_positions(trades_client.base_url() or None)
        return pp.rows_held_in_trades(rows, body)

    service = pp.PremarketPlanService({"watchlist": watchlist, "held_overnight": held_overnight, "contexts": contexts, "daily": daily, "scanner": scanner, "picks": picks, "indices": indices, "budget": budget,
                                      "mode": mode, "kite_state": kite_state, "go_no_go": go_no_go, "regime": regime, "ban": ban,
                                      "outcomes": outcomes, "static": static},
                                     serve_while_rebuilding_seconds=PLAN_SERVE_STALE_S,   # T-966 / T-1677
                                     stamp=lambda: jobs_written_stamp(idea_store.database_path))
    router = APIRouter()

    @router.get("/api/ideas/premarket-plan")
    async def premarket_plan():
        return await service.plan()

    live_lock = asyncio.Lock()
    live_kept: dict = {}          # the shared answer {at, body}
    live_refresh: dict = {}       # T-4038: the one background read behind a served answer {task}
    crossed: dict = {}            # (session, symbol, level) -> 'HH:MM': a crossing's minute never changes
    asked: dict = {}              # (session, symbol, level) -> monotonic time of the last ask

    async def crossing_minute(item: dict, session: str) -> str | None:
        """The minute a level was crossed, from the stream's closed 1-minute bars (no Kite call: market-data's stored
        instrument master names the token, the collector holds the bars). None for a name off the stream."""
        import shared.session
        from urllib.parse import urlencode
        from datetime import date
        from ideas import bar_source, tomorrow_watchlist_read as twr
        engine, opens = bar_source.default_engine(), shared.session.session_open_at(date.fromisoformat(session))
        if engine is None or opens is None:
            return None
        base = market_data_url(str(getattr(config, "insight_data_url", "") or "") or None)
        span = urlencode({"symbol": item["symbol"], "from": f"{session} 00:00:00", "to": f"{session} 00:00:00"})
        reply = await within(get(f"{base}/api/market/recorded?{span}"), 3.0)
        token = reply.json().get("token") if reply.status_code == 200 else None
        if not token:
            return None
        async with service_client(3.0) as client:
            answer = await engine.minute_bars(client, int(token), opens)
        return twr.first_crossing(answer[0], item["level"], item["way"]) if answer else None

    async def fill_crossings(inputs, body, now) -> dict:
        from ideas import tomorrow_watchlist_read as twr
        session = body.get("target_session")
        for kept in (crossed, asked):
            for old in [k for k in kept if k[0] != session]:
                kept.pop(old)

        async def one(item: dict) -> None:
            key = (session, item["symbol"], item["level"])
            if key in crossed or clk.monotonic() - asked.get(key, -CROSSING_RETRY_S) < CROSSING_RETRY_S:
                return
            asked[key] = clk.monotonic()
            try:
                minute = await crossing_minute(item, session)
            except Exception as exc:   # noqa: BLE001 - display input: the card says the time was not recorded
                _log.info("watchlist_crossing_unread error=%s", type(exc).__name__)
                return
            if minute:
                crossed[key] = minute
        await asyncio.gather(*(one(item) for item in twr.crossings_due(inputs, body, now)))
        return {k[1:]: v for k, v in crossed.items()}

    async def build_live() -> dict:
        """One live read of the watchlist (the caller holds ``live_lock``): inputs, one quote batch, the crossings."""
        from ideas import tomorrow_watchlist_read as twr
        now = clk.now(IST)
        inputs = await asyncio.to_thread(twr.live_inputs, idea_store.database_path, idea_store.daily_bars_since)
        names, quotes = twr.quotes_wanted(inputs, now), None
        if names:
            try:
                quotes = await within(manager.fetch_zerodha_quotes(names), QUOTE_DEADLINE_S)
            except Exception as exc:   # noqa: BLE001 - display input: the card says there is no quote
                _log.info("watchlist_live_no_quotes error=%s", type(exc).__name__)
        body = twr.live_view(inputs, quotes, {}, now)
        body = twr.live_view(inputs, quotes, await fill_crossings(inputs, body, now), now)
        row = inputs.get("row") or {}
        picks = (row.get("body") or {}).get("picks") or []
        if picks:
            statuses = await asyncio.to_thread(_watchlist_statuses, idea_store,
                                               (row.get("body") or {}).get("target_session", ""), picks)
            articles = await _watchlist_articles(picks)
            for item in picks:
                symbol = str(item.get("symbol") or "")
                live = body["picks"].get(symbol)
                if live is None:
                    continue
                call = str(live.get("call") or "")   # tomorrow_watchlist_result.call_words: a mixed pick can trigger either side
                sides = ("CE", "PE") if "either way" in call else ("PE",) if call.startswith("PE") else ("CE",)
                held = [statuses[(symbol, s)] for s in sides if (symbol, s) in statuses]
                live["status"] = (next((h for h in held if h["word"] == "Triggered"), held[0]) if held
                                  else _fallback_watchlist_status(live))
                live["news"] = articles.get(symbol, [])
        live_kept.update(at=clk.monotonic(), body=body)
        return body

    async def refresh_live() -> None:
        """The one background read behind a served answer: skipped when another read already renewed it."""
        try:
            async with live_lock:
                if live_kept and clk.monotonic() - live_kept["at"] < WATCHLIST_LIVE_CACHE_S:
                    return
                await build_live()
        except Exception as exc:   # noqa: BLE001 - the served answer stays; the next read asks again
            _log.warning("watchlist_live_refresh_failed error=%s", type(exc).__name__)

    @router.get("/api/ideas/premarket-plan/watchlist-live")
    async def watchlist_live():
        """Owner 7 Nov 2026: the move of each pick since the list, against its call, and its level's state. One answer for
        every tab, one quote batch at most (only while the list's session trades), no Kite call per card. Read only.
        T-4038: an answer older than the shared period but younger than WATCHLIST_LIVE_STALE_S is served at once while one
        background read replaces it."""
        age = clk.monotonic() - live_kept["at"] if live_kept else None
        if age is not None and age < WATCHLIST_LIVE_CACHE_S:
            return live_kept["body"]
        if age is not None and age < WATCHLIST_LIVE_STALE_S:
            body = live_kept["body"]
            if live_refresh.get("task") is None or live_refresh["task"].done():
                live_refresh["task"] = asyncio.ensure_future(refresh_live())
            return body
        async with live_lock:
            if live_kept and clk.monotonic() - live_kept["at"] < WATCHLIST_LIVE_CACHE_S:
                return live_kept["body"]
            return await build_live()

    router.watchlist_live = watchlist_live   # T-3287: the Desk view's Watch band reads the same one answer
    router.plan = lambda: service.plan()   # T-3755 / T-3750: the what-changed pass and the briefs read this same one plan (its cached build), never their own
    return router
