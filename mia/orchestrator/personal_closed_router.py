"""GET /api/orchestrator/personal/closed: the user's closed legs for the desk v2 Review card (8 Oct 2026).

Read-only pass-through of the Trade Tracker's own closed-leg records (`/api/tracker/personal/positions?status=all`),
limited to the fields the "what happened, what to learn" card needs: the MIA rule stop recorded at entry, the trail,
targets, the first entry the levels are anchored to, the user's own plan, charges and their basis, events and fills.
Nothing is recomputed here, nothing is written, and no account body or credential is passed on. The plan exit time comes from config/early_exit.yaml
time_stop.last_exit_ist, read through the early-exit loader. Every unknown is null with a reason.
T-620 (D-04): each item carries the Tracker's per-leg P&L contract (gross / charges / net since entry and today, with
basis or reason; orchestrator/pnl_contract.py) plus the aliases gross_pnl / net_pnl / net_pnl_reason / charges of
its since-entry figures, so the Review card reads the one figure Personal trades shows instead of deriving charges.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query

from orchestrator import pnl_contract

log = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
KEEP = ("id", "tradingsymbol", "display_name", "name", "exchange", "instrument_token", "kind", "underlying", "expiry",
        "strike", "option_type", "product", "side", "quantity", "lots", "lot_size", "leg_no", "max_quantity",
        "avg_price", "avg_basis", "entry_price", "anchor_entry", "realised", "pnl_basis", "opened_at",
        "opened_at_basis", "first_seen", "status", "closed_at", "exit_price", "exit_price_basis", "levels", "risk",
        "user_plan", "risk_inputs", "events", "fills", "fill_count", "fills_reason", "exit_source",
        "exit_source_reason")
PLAN_SOURCE = "config/early_exit.yaml time_stop.last_exit_ist"


def _loopback(url: Any) -> bool:
    """Parsed scheme + exact loopback host (a prefix test let http://127.0.0.1.evil.example through)."""
    from orchestrator.loopback_url import is_internal_service_url
    return isinstance(url, str) and is_internal_service_url(url)


async def fetch_tracker(tracker_url: str | None) -> tuple[dict | None, str | None]:
    if not tracker_url:
        return None, "Trade Tracker URL not configured"
    if not _loopback(tracker_url):
        return None, "Trade Tracker URL is not an approved local service address"
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{tracker_url.rstrip('/')}/api/tracker/personal/positions",
                                        params={"status": "all"})
        response.raise_for_status()
        return response.json(), None
    except Exception as exc:  # noqa: BLE001 - unknown is shown as unknown
        return None, f"Trade Tracker unreachable ({type(exc).__name__})"


def plan_exit() -> dict:
    """The plan exit time (policy) from early_exit.yaml; null + reason when the file is unreadable or the cause off."""
    try:
        from orchestrator.ideas import early_exit
        cfg = early_exit.load_config()["time_stop"]
        return {"last_exit_ist": cfg["last_exit"].strftime("%H:%M"), "enabled": bool(cfg.get("enabled")),
                "source": PLAN_SOURCE, "reason": None}
    except Exception as exc:  # noqa: BLE001 - an invalid file: unknown, with the reason
        return {"last_exit_ist": None, "enabled": None, "source": PLAN_SOURCE,
                "reason": f"{PLAN_SOURCE} not readable ({type(exc).__name__})"}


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
                "available": items is not None, "reason": bad, "plan_exit": plan_exit(),
                "source": "Trade Tracker personal positions (fills basis); read-only", "mode": "READ_ONLY"}

    return router
