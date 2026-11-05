"""Ideas router: the ideas config read and the personal-trade routes (rule levels, positions, Tracker personal
events) (T-2146: moved out of ideas/router.py build_router unchanged)."""
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

from fastapi import APIRouter, Body, HTTPException

from ideas import clock as clk
from ideas.ideas.params import STAGED_TIME_KEYS, load_params, staged_time
from ideas.ideas.series import IST
from ideas.inbox import ALERT_ONLY


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    config, service, live = ctx.config, ctx.service, ctx.live

    @router.get("/api/ideas/list/config")
    async def ideas_config():
        params = load_params()
        from ideas.ideas.risk_gate import load_config
        risk, risk_version = load_config()
        # Limits the approval cards check against; read from risk.yaml, never duplicated in the dashboard.
        # T-400: there is no rupee ceiling. The per-trade figure is the computed 1R (Kite start-of-day cash x your
        # risk_pct) and the daily one the computed daily budget; both ADVISORY (D-006), null when unknown.
        from ideas import guardrails, risk_budget_router
        guard = guardrails.load()
        on = guard.get("enabled") is True
        try:
            _, budget = await risk_budget_router.current_budget()
        except Exception:  # noqa: BLE001 - unknown stays unknown
            budget = {}
        limits = {"one_r_rupees": budget.get("one_r"), "daily_budget_rupees": budget.get("daily_budget_rupees"),
                  "risk_pct": budget.get("risk_pct"), "daily_limit_r": budget.get("daily_limit_r"),
                  "capital_source": budget.get("equity_source"), "unavailable": budget.get("unavailable") or {},
                  "limits_enforcement": "ADVISORY", "guardrails_enabled": on,
                  "min_risk_reward": (risk.get("entry") or {}).get("min_risk_reward"),
                  "rr_basis": (risk.get("entry") or {}).get("rr_basis") or "t1",
                  "idea_gate": risk.get("idea_gate"), "config_version": risk_version,   # T-2134: no trading mode
                  # 8 Oct 2026: advisory facts on the desk (D-006, never a gate): trades/day and the last entry time
                  "max_trades_per_day": guard.get("trades_per_day") if on else None,
                  "last_entry_time": (risk.get("entry") or {}).get("last_new_entry_time_ist")}
        # T-225: the backtest gate block (mode advisory: the card shows each event's stored verdict; nothing re-decides it)
        gate = risk.get("backtest_gate") if isinstance(risk.get("backtest_gate"), dict) else None
        parameters = {k: v for k, v in params.items() if k != "config_version"}
        if isinstance(parameters.get("staged"), dict):   # T-2500: staged times are schedule anchors; the page gets today's clock times
            day, resolved = clk.now(IST).date(), dict(parameters["staged"])
            for key in STAGED_TIME_KEYS:
                try:
                    resolved[key] = staged_time(resolved, key, day).strftime("%H:%M")
                except ValueError:
                    resolved[key] = None   # unresolvable: the page says "not in this answer"
            parameters["staged"] = resolved
        return {"config_version": params["config_version"], "algorithm_version": params["algorithm_version"],
                "parameters": parameters, "risk_limits": limits,
                "backtest_gate": gate}

    # ── Personal trades (the user's own broker positions): rule levels + evidence events, decision support only ──

    @router.post("/api/ideas/levels")
    async def personal_levels(body: dict = Body(...)):
        """MIA rule levels (stop, targets, trailing, risk) for a position the user holds; UNAVAILABLE with
        reasons when an input is missing. Never sizes, approves or places anything."""
        from ideas.ideas.levels import levels_for
        return await levels_for(service, body)

    @router.get("/api/ideas/signal-plan")
    async def signal_plan(tradingsymbol: str, side: str):
        """T-2792 (owner 5 Nov 2026: held trades follow the latest MarketMind signal levels): the latest ACTIVE signal
        plan on this contract and side (ideas.ideas.levels.latest_signal_plan). Read-only; never sizes, approves or
        places anything."""
        from ideas.ideas.levels import latest_signal_plan
        return await latest_signal_plan(service, tradingsymbol, side)

    @router.get("/api/ideas/personal/positions")
    async def personal_positions():
        """Read-only pass-through of the Tracker's open personal positions, so the Markets tab can chart the user's
        own trades (user, 5 Oct 2026). Only chart fields are returned; no account body, nothing written."""
        import httpx
        url = getattr(config, "trade_tracker_url", None)
        if not url:
            raise HTTPException(503, "Trade Tracker URL not configured")
        from ideas.loopback_url import service_client   # T-1568: shared TLS context
        try:
            async with service_client(5) as client:
                response = await client.get(f"{url.rstrip('/')}/api/trades/personal/positions")
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(503, f"Trade Tracker unreachable: {type(exc).__name__}") from exc
        keep = ("id", "tradingsymbol", "display_name", "exchange", "instrument_token", "underlying", "kind", "option_type",
                "strike", "expiry", "side", "quantity", "avg_price", "status", "levels",
                "level_sources", "price")   # T-1311 / T-1327: the one level block (MIA vs yours) and the one price
        items = [{k: p.get(k) for k in keep} for p in body.get("items") or []
                 if str(p.get("status") or "").upper() != "CLOSED" and p.get("quantity")]
        return {"as_of": body.get("as_of"), "items": items, "mode": "WATCH_ONLY"}

    @router.post("/api/ideas/inbox/personal-events")
    async def accept_personal_event(event: dict = Body(...)):
        """Trade Tracker PERSONAL_TRADE events (the user's own positions). Filed as category PERSONAL_TRADE with the
        Tracker's own message; the fixed label below is always prepended. T-229: status ALERT_ONLY (alerts feed and the
        position's alert log; never pending, never approvable). The T-218 card fields stay in the payload."""
        event_id = event.get("event_id")
        message = str(event.get("message") or "").strip()
        if not isinstance(event_id, str) or not event_id.strip() or not message:
            raise HTTPException(422, "A stable event_id and message are required")
        if event.get("category") != "PERSONAL_TRADE" or event.get("source") != "PERSONAL":
            raise HTTPException(422, "Only PERSONAL_TRADE events from source PERSONAL are accepted here")
        prefix = "Your position (personal trade) — rule levels, decision support only, no orders placed"
        text = message if message.startswith(prefix) else f"{prefix}. {message}"
        title = f"{event.get('event_type') or 'EVENT'} · {event.get('tradingsymbol') or event.get('underlying') or ''} (personal)"
        try:
            item = await asyncio.to_thread(lambda: live.inbox.accept(   # T-564: SQLite write off the loop
                event_id=event_id, source="TRACKER", category="PERSONAL_TRADE", title=title, message=text,
                payload=event, symbol=event.get("underlying"), event_at=event.get("event_timestamp"),
                status=ALERT_ONLY))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        from ideas.ideas import monitor
        if event.get("event_type") in monitor.LINK_ON_EVENTS and getattr(live, "mode", "LIVE") == "LIVE":
            # T-2030: link the new position to its idea now, in the background (the Tracker's delivery of its next
            # event is not held for it); the 30 s early-exit worker pass stays the safety net
            task = asyncio.ensure_future(monitor.link_on_open(live, getattr(config, "trade_tracker_url", None)))
            link_tasks.add(task)
            task.add_done_callback(link_done)
        return {"status": "accepted", "event_id": item["event_id"], "inbox_status": item["status"]}

    link_tasks: set[asyncio.Future] = set()   # T-2030: open-event links, referenced until done

    def link_done(task: asyncio.Future) -> None:
        link_tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logging.getLogger(__name__).warning("link_on_open_failed error=%s (the early-exit worker pass links it)",
                                                type(task.exception()).__name__)
