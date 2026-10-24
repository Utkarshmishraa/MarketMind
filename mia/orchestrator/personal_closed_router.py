"""GET /api/orchestrator/personal/closed: the user's closed legs for the desk v2 Review card (8 Oct 2026).

Read-only pass-through of the Trade Tracker's own closed-leg records (`/api/tracker/personal/positions?status=all`),
limited to the fields the "what happened, what to learn" card needs: the MIA rule stop recorded at entry, the trail,
targets, the first entry the levels are anchored to, the user's own plan, charges and their basis, events and fills.
Nothing is recomputed here, nothing is written, and no account body or credential is passed on. Every unknown is null
with a reason.
T-620 (D-04): each item carries the Tracker's per-leg P&L contract (gross / charges / net since entry and today, with
basis or reason; orchestrator/pnl_contract.py) plus the aliases gross_pnl / net_pnl / net_pnl_reason / charges of
its since-entry figures, so the Review card reads the one figure Personal trades shows instead of deriving charges.
T-1525: `review` is the Tracker's closed-trade rule review (KEPT / BROKEN checks, the plan exit time included),
passed through and rendered as is; the plan_exit block this route used to add for the card's own check is gone.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query

from orchestrator import pnl_contract
from orchestrator.loopback_url import is_internal_service_url as _loopback, service_client, within

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
KEEP = ("id", "tradingsymbol", "display_name", "name", "exchange", "instrument_token", "kind", "underlying", "expiry",
        "strike", "option_type", "product", "side", "quantity", "lots", "lot_size", "leg_no", "max_quantity",
        "avg_price", "avg_basis", "entry_price", "anchor_entry", "realised", "pnl_basis", "opened_at",
        "opened_at_basis", "first_seen", "status", "closed_at", "exit_price", "exit_price_basis", "levels", "risk",
        "user_plan", "risk_inputs", "events", "fills", "fill_count", "fills_reason", "exit_source",
        "exit_source_reason", "review",
        # T-1813: the Tracker's one trade R of the leg (trade_tracker.personal_trades.closed_r), shown as is
        "r_multiple", "r_gross", "r_net", "r_basis", "r_stop", "r_stop_source", "r_anchor", "risk_per_unit")


async def fetch_tracker(tracker_url: str | None) -> tuple[dict | None, str | None]:
    if not tracker_url:
        return None, "Trade Tracker URL not configured"
    if not _loopback(tracker_url):
        return None, "Trade Tracker URL is not an approved local service address"
    async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(5) as client:
            return await client.get(f"{tracker_url.rstrip('/')}/api/tracker/personal/positions",
                                    params={"status": "all"})
    try:
        response = await within(call(), 5)
        response.raise_for_status()
        return response.json(), None
    except Exception as exc:  # noqa: BLE001 - unknown is shown as unknown
        return None, f"Trade Tracker unreachable ({type(exc).__name__})"


def closed_items(body: Any, day: str | None) -> tuple[list[dict] | None, str | None]:
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return None, "unexpected Trade Tracker response"
    out = []
    for item in body["items"]:
        if not isinstance(item, dict) or str(item.get("status") or "").upper() != "CLOSED":
            continue
        if day:
            try:
                closed = datetime.fromisoformat(str(item.get("closed_at")).replace("Z", "+00:00"))
            except ValueError:
                continue
            if closed.astimezone(IST).date().isoformat() != day:
                continue
        out.append({**{k: item.get(k) for k in KEEP}, **pnl_contract.contract_of(item),
                    **pnl_contract.closed_aliases(item)})
    return out, None


def build_router(tracker_url: str | None = None,
                 fetch: Callable[[str | None], Awaitable[tuple[dict | None, str | None]]] = fetch_tracker,
                 clock: Callable[[], datetime] | None = None) -> APIRouter:
    router = APIRouter()
    now_fn = clock or (lambda: datetime.now(timezone.utc))

    @router.get("/api/orchestrator/personal/closed")
    async def personal_closed(date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        day = date or now_fn().astimezone(IST).date().isoformat()
        body, reason = await fetch(tracker_url)
        items, bad = closed_items(body, day) if body is not None else (None, reason)
        if items is None:
            log.warning("personal_closed_unavailable reason=%s", bad)
        return {"as_of": (body or {}).get("as_of"), "date": day, "items": items or [],
                "available": items is not None, "reason": bad,
                "source": "Trade Tracker personal positions (fills basis); read-only", "mode": "READ_ONLY"}

    return router
