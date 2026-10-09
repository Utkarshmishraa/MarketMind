"""GET /api/orchestrator/risk-budget, GET /api/orchestrator/risk-day and POST /api/orchestrator/risk-budget/size
(T-323, T-400). Read-only, information only: no enforcement, no order, no broker write.

The capital base comes from Athena's read-only Kite margins route over loopback (T-400.1; the route refuses LAN and
phone requests and returns only opening_balance, live_balance, collateral, fetched_at, source). The day's first read
is frozen (orchestrator/capital_snapshot.py). The daily budget reads the user's own legs from the Trade Tracker. Every
unknown is UNAVAILABLE with a reason; nothing is invented.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body

from orchestrator import capital_snapshot, daily_budget, risk_budget as rb

log = logging.getLogger(__name__)
_ATHENA_REASONS = {"SESSION_INVALID": "Kite session not valid on this machine today",
                   "KITE_NOT_CONFIGURED": "Kite is not configured on this machine",
                   "KITE_MARGINS_UNAVAILABLE": "Kite did not return margins"}
_state: dict[str, Any] = {"tracker_url": None}


def _loopback(url: Any) -> bool:
    """Parsed scheme + exact loopback host (a prefix test let http://127.0.0.1.evil.example through)."""
    from orchestrator.loopback_url import is_loopback_url
    return isinstance(url, str) and is_loopback_url(url)


async def fetch_margins(cfg: dict) -> tuple[dict | None, str | None]:
    """(normalised margins, None) or (None, reason). Loopback services only; anything else is ignored, not called."""
    url = (cfg.get("equity") or {}).get("source_url")
    if not _loopback(url):
        return None, "Kite margins unavailable: risk_budget.equity.source_url is not a loopback URL"
    try:
        import httpx
        timeout = rb._num((cfg.get("equity") or {}).get("timeout_seconds")) or 3.0
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url)
        if response.status_code != 200:
            try:
                code = str(response.json().get("detail") or "")
            except ValueError:
                code = ""
            return None, f"Kite margins unavailable: {_ATHENA_REASONS.get(code, f'Athena HTTP {response.status_code}')}"
        return capital_snapshot.margins_from_body(response.json())
    except Exception as exc:  # noqa: BLE001 - unknown capital is a valid answer, never a number
        log.warning("risk_budget_margins_unavailable error=%s", type(exc).__name__)
        return None, f"Kite margins unavailable: Athena unreachable ({type(exc).__name__})"


async def current_budget(now: datetime | None = None) -> tuple[dict, dict]:
    """(risk_budget config, budget body) from today's frozen Kite base and this read's live cash."""
    cfg = rb.load_config()
    now = now or datetime.now(timezone.utc)
    margins, reason = await fetch_margins(cfg)
    # T-530 (9 Oct stalls): capital() writes the day's snapshot row; on the event loop that write waited the 30 s
    # busy_timeout whenever another writer held the lock and froze every route. It runs in a worker thread now.
    cap = await asyncio.to_thread(capital_snapshot.capital, cfg, margins, reason, now)
    return cfg, rb.build_budget(cfg, cap, reason)


def legs_from_tracker(body: Any) -> tuple[list[dict] | None, str | None]:
    """The Tracker's per-leg risk inputs (status=all body). None + reason when unusable (never an empty, clean day)."""
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return None, "unexpected Trade Tracker response"
    legs = []
    for item in body["items"]:
        if not isinstance(item, dict):
            continue
        inputs = item.get("risk_inputs")
        if not isinstance(inputs, dict):
            return None, f"the Tracker sent no risk inputs for {item.get('name') or item.get('tradingsymbol')}"
        legs.append(inputs)
    return legs, None


async def fetch_legs(tracker_url: str | None) -> tuple[list[dict] | None, str | None]:
    if not tracker_url:
        return None, "Trade Tracker not configured"
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{tracker_url.rstrip('/')}/api/tracker/personal/positions",
                                        params={"status": "all"})
        response.raise_for_status()
        return legs_from_tracker(response.json())
    except Exception as exc:  # noqa: BLE001 - unknown is shown as unknown
        return None, f"Trade Tracker unreachable ({type(exc).__name__})"


def day_block(budget: dict, legs: list[dict] | None, reason: str | None, costs: dict | None = None) -> dict:
    out = daily_budget.compute(budget.get("one_r"), budget.get("daily_limit_r"), legs,
                               costs if costs is not None else rb.load_costs(), reason, budget.get("equity"))
    out["as_of"] = datetime.now(timezone.utc).isoformat()
    out["sources"] = {"one_r": "risk budget (Kite start-of-day cash x your risk_pct)",
                      "legs": "Trade Tracker personal positions (fills basis, today IST)",
                      "charges": "fills (actual) and config/costs.yaml (modelled exit at the stop)"}
    return out


def build_router(repository=None, tracker_url: str | None = None) -> APIRouter:
    if repository is not None:
        capital_snapshot.bind(repository)
    _state["tracker_url"] = tracker_url
    router = APIRouter()

    @router.get("/api/orchestrator/risk-budget")
    async def risk_budget():
        return (await current_budget())[1]

    @router.get("/api/orchestrator/risk-day")
    async def risk_day():
        _, budget = await current_budget()
        legs, reason = await fetch_legs(_state["tracker_url"])
        return day_block(budget, legs, reason)

    @router.post("/api/orchestrator/risk-budget/size")
    async def size(body: dict = Body(...)):
        cfg, budget = await current_budget()
        legs, reason = await fetch_legs(_state["tracker_url"])
        daily = day_block(budget, legs, reason)
        g = lambda k: body.get(k)  # noqa: E731
        targets = g("targets") if isinstance(g("targets"), list) else ([g("target1")] if rb._num(g("target1")) else [])
        return rb.idea_sizing(budget, cfg, entry=rb._num(g("entry")), stop=rb._num(g("stop")),
                              lot_size=int(g("lot_size")) if rb._num(g("lot_size")) else None,
                              lots=rb._num(g("lots")), targets=[t for t in targets if rb._num(t) is not None],
                              kind=str(g("kind") or "OPTION").upper(), side=str(g("side") or "BUY").upper(),
                              t1_rate=rb._num(g("t1_rate")), n=int(g("n")) if rb._num(g("n")) else None,
                              hit_rate_lb=rb._num(g("hit_rate_lb")), daily=daily,
                              spread=rb._num(g("spread")), rr_basis=str(g("rr_basis") or "t1").lower())

    return router
