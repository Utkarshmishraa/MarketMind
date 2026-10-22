"""GET /api/orchestrator/personal/summary: a compact, read-only summary of the user's own trades today for AIAD's
trade desk (review S6, 8 Oct 2026).

AIAD's desk said "nothing is traded" while the user had 33 personal trades. This route gives it a small, projected
view of the day from the Trade Tracker (`/api/tracker/personal/positions?status=all`, the same body the risk-day and
Review card read) plus today's facts: realised net and open risk at the stops (T-887: no personal 1R or daily
budget exists, T-882; the same facts as `/api/orchestrator/risk-day`). Only named fields are copied: no fills, no order or trade ids, no instrument tokens, no
account body and no credential ever leave this route. Everything is ADVISORY (D-006): personal limits never gate
anything, and the system never places, changes or cancels an order. Unknown figures stay null with a reason.
"""
from __future__ import annotations

import logging
from collections import Counter
from typing import Any, Awaitable, Callable

from fastapi import APIRouter

from orchestrator import pnl_contract

log = logging.getLogger(__name__)

LABEL = ("ADVISORY, read-only: your own trades today from the Trade Tracker (fills basis). MarketMind never places, "
         "changes or cancels an order; personal limits are advisory and never block anything (D-006).")
OPEN_LEGS_MAX = 8
CLOSED_SAMPLE_MAX = 6
# T-887: facts only; the old one_r / daily_limit_r / daily_budget / remaining / used_pct keys are not copied
RISK_KEEP = ("realised_net", "open_risk", "used", "enforcement", "blocking")
USED_BASIS = ("used = open risk to the stops minus today's realised net P&L after charges, never below 0: profit is "
              "not a loss, so a day in net profit with no open trades has 0 at risk")


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _text(value: Any, limit: int = 140) -> str | None:
    if value is None:
        return None
    s = str(value)
    return s if len(s) <= limit else s[:limit] + "…"


def _position(side: Any) -> str | None:
    # Wording the AIAD answer guard accepts when echoed (it rejects the bare words buy / sell / short).
    return {"BUY": "long (bought)", "SELL": "written (sold first)"}.get(str(side or "").upper())


def _open_leg(item: dict) -> dict:
    now = item.get("risk_now") if isinstance(item.get("risk_now"), dict) else {}
    levels = item.get("levels") if isinstance(item.get("levels"), dict) else {}
    verdict = item.get("verdict") if isinstance(item.get("verdict"), dict) else {}
    broken = [r for r in verdict.get("rules_broken") or [] if isinstance(r, dict)]
    return {"name": _text(item.get("name") or item.get("tradingsymbol"), 60), "kind": item.get("kind"),
            "position": _position(item.get("side")), "quantity": _num(item.get("quantity")), "lots": item.get("lots"),
            "average_entry": _num(item.get("avg_price")), "last_price": _num(item.get("ltp")),
            "initial_rule_stop": _num(levels.get("stop")),
            "current_stop": _num(now.get("stop")) if now.get("stop") is not None else _num(levels.get("current_stop")),
            "r_multiple_now": _num(now.get("r_multiple_now")),
            "risk_at_stop_rupees": _num(now.get("risk_at_stop")),   # T-887: no R against a personal 1R
            "unrealised": _num(item.get("unrealised")), "carried": bool(item.get("carried")),
            "rules_broken_advisory": [{"rule": _text(r.get("rule"), 40), "text": _text(r.get("text"))}
                                      for r in broken[:4]]}


def _closed_leg(item: dict) -> dict:
    """T-620: a closed leg's gross, charges and net are the Tracker's per-leg contract (since entry, the figure
    Personal trades shows; today's alongside), never recomputed; unknown = None + reason."""
    c = pnl_contract.contract_of(item)
    return {"name": _text(item.get("name") or item.get("tradingsymbol"), 60), "kind": item.get("kind"),
            "position": _position(item.get("side")), "closed_at": item.get("closed_at"),
            # an older Tracker without the contract: its own realised figure, as before (never recomputed)
            "realised_gross": _num(c["gross_since_entry"] if item.get("pnl_contract") else item.get("realised")),
            "charges": _num(c["charges_since_entry"]),
            "realised_net": _num(c["net_since_entry"]),
            "net_reason": _text(c["net_since_entry_reason"]) if c["net_since_entry"] is None else None,
            "pnl_today": _num(c["pnl_today"]), "charges_today": _num(c["charges_today"]),
            "net_today": _num(c["net_today"]),
            "basis": "Tracker P&L contract: gross / charges / net since entry (FIFO fills, config/costs.yaml); "
                     "*_today = the exit day with a carried lot from the previous close",
            "exit_source": _text(item.get("exit_source"), 40)}


def tracker_has_budget(body: Any) -> bool:
    return isinstance(body, dict) and isinstance(body.get("day"), dict) and isinstance(body["day"].get("budget"), dict)


def summarise(body: Any, risk: dict | None, risk_reason: str | None = None) -> dict:
    """The compact summary from the Tracker's status=all body; the budget is the Tracker's day.budget (T-613), the
    risk-day block only when the Tracker has none. Pure; tested directly."""
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return {"available": False, "reason": "unexpected Trade Tracker response", "label": LABEL}
    items = [i for i in body["items"] if isinstance(i, dict)]
    closed = [i for i in items if str(i.get("status") or "").upper() == "CLOSED"]
    opened = [i for i in items if str(i.get("status") or "").upper() == "OPEN"]
    day = body.get("day") if isinstance(body.get("day"), dict) else {}
    closed.sort(key=lambda i: str(i.get("closed_at") or ""), reverse=True)
    out: dict[str, Any] = {
        "available": True, "reason": None, "label": LABEL, "as_of": body.get("as_of"), "date": day.get("date"),
        "day_totals": {
            "completed_trades": day.get("trades", len(closed)), "open_legs": day.get("open_legs", len(opened)),
            "entries_today": day.get("entries_today"), "entries_limit_advisory": day.get("entries_limit"),
            "wins": day.get("wins"), "losses": day.get("losses"),
            "closed_realised_gross": _num(day.get("closed_gross")), "closed_charges": _num(day.get("costs")),
            "closed_realised_net": _num(day.get("closed_net")),
            "realised_gross_incl_partial_exits": _num(day.get("realised")), "unrealised": _num(day.get("unrealised")),
            "basis": "gross FIFO from Kite fills; charges from config/costs.yaml per executed order; net = gross - charges",
        },
        "exit_source_counts": dict(Counter(str(i.get("exit_source") or "UNKNOWN") for i in closed)),
        "open_legs": [_open_leg(i) for i in opened[:OPEN_LEGS_MAX]],
        "closed_legs_latest": [_closed_leg(i) for i in closed[:CLOSED_SAMPLE_MAX]],
        "closed_legs_note": f"the latest {min(len(closed), CLOSED_SAMPLE_MAX)} of {len(closed)} closed legs; "
                            "totals are in day_totals",
        "r_basis": "R now = (last price - average entry) / |average entry - stop recorded at entry| of the leg itself",
    }
    # T-613: the Tracker's own day.budget (TODAY's basis since T-539: a carried lot from the previous close) is THE
    # figure the Tracker shows; the Orchestrator risk-day block is only the fallback when the Tracker has none.
    tracker_budget = day.get("budget") if isinstance(day.get("budget"), dict) else None
    source = tracker_budget if tracker_budget is not None else risk
    if isinstance(source, dict):
        budget = {k: source.get(k) for k in RISK_KEEP}
        unavailable = source.get("unavailable") if isinstance(source.get("unavailable"), dict) else {}
        budget["unavailable"] = {str(k)[:40]: _text(v) for k, v in list(unavailable.items())[:6]}
        budget["note"] = "Facts only (T-882): realised net and open risk at the stops; no personal limit applies"
        budget["used_basis"] = USED_BASIS
        budget["source"] = ("Trade Tracker day budget (today's basis)" if tracker_budget is not None
                            else "Orchestrator risk-day (Tracker day budget missing)")
        out["risk_today"] = budget
    else:
        out["risk_today"] = {"available": False, "reason": risk_reason or "risk budget unavailable",
                             "enforcement": "ADVISORY"}
    return out


async def fetch_past_day(tracker_url: str | None, day: str) -> tuple[dict | None, str | None]:
    """Read that session's closed trades; today's positions endpoint is deliberately not reused for a past date."""
    from orchestrator.personal_closed_router import _loopback
    if not tracker_url:
        return None, "Trade Tracker URL not configured"
    if not _loopback(tracker_url):
        return None, "Trade Tracker URL is not a loopback address"
    from orchestrator.loopback_url import service_client, within

    async def call():   # T-1381: shared TLS context (no CA-bundle load on the loop) + a total deadline
        async with service_client(5) as client:
            return await client.get(f"{tracker_url.rstrip('/')}/api/tracker/personal/trades",
                                    params={"from": day, "to": day})
    try:
        response = await within(call(), 5)
        response.raise_for_status()
        return response.json(), None
    except Exception as exc:  # noqa: BLE001 - unknown historical data is stated, never substituted with today's
        return None, f"Trade Tracker historical read failed ({type(exc).__name__})"


def summarise_past_day(body: Any, day: str) -> dict:
    """Compact historical closed-trade summary from the Tracker's date-filtered fills endpoint."""
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        return {"available": False, "date": day, "reason": "unexpected Trade Tracker historical response"}
    items = [item for item in body["items"] if isinstance(item, dict)]
    gross = [_num(item.get("gross_pnl")) for item in items]
    net = [_num(item.get("net_pnl")) for item in items]
    known_net = [value for value in net if value is not None]
    return {"available": True, "date": day, "source": "Trade Tracker date-filtered closed trades (fills basis)",
            "day_totals": {"completed_trades": len(items), "wins": sum(value > 0 for value in known_net),
                           "losses": sum(value < 0 for value in known_net),
                           "unknown_net": sum(value is None for value in net),
                           "closed_realised_gross": round(sum(gross), 2) if all(v is not None for v in gross) else None,
                           "closed_realised_net": round(sum(net), 2) if all(v is not None for v in net) else None},
            "closed_legs_latest": [{"name": _text(item.get("name") or item.get("tradingsymbol"), 60),
                                    "kind": item.get("kind"), "position": _position(item.get("side")),
                                    "closed_at": item.get("exit_at"), "realised_gross": _num(item.get("gross_pnl")),
                                    "realised_net": _num(item.get("net_pnl")), "r_multiple": _num(item.get("r_multiple"))}
                                   for item in items[-CLOSED_SAMPLE_MAX:]],
            "note": "Historical closed trades only; open legs and current risk-day budget are not included."}


async def _risk_block(body: Any) -> tuple[dict | None, str | None]:
    """Today's facts (realised net, open risk), computed exactly like GET /api/orchestrator/risk-day."""
    try:
        from orchestrator import risk_budget_router as rbr
        _, budget = await rbr.current_budget()
        legs, reason = rbr.legs_from_tracker(body)
        return rbr.day_block(budget, legs, reason), None
    except Exception as exc:  # noqa: BLE001 - unknown is shown as unknown
        log.warning("personal_summary_risk_unavailable error=%s", type(exc).__name__)
        return None, f"risk budget unavailable ({type(exc).__name__})"


def build_router(tracker_url: str | None = None,
                 fetch: Callable[[str | None], Awaitable[tuple[dict | None, str | None]]] | None = None,
                 risk: Callable[[Any], Awaitable[tuple[dict | None, str | None]]] = _risk_block) -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/personal/summary")
    async def personal_summary():
        from orchestrator.personal_closed_router import fetch_tracker
        body, reason = await (fetch or fetch_tracker)(tracker_url)
        if body is None:
            log.warning("personal_summary_unavailable reason=%s", reason)
            return {"available": False, "reason": reason, "label": LABEL, "mode": "READ_ONLY"}
        block, risk_reason = (None, None) if tracker_has_budget(body) else await risk(body)
        return {**summarise(body, block, risk_reason), "mode": "READ_ONLY",
                "source": "Trade Tracker personal positions + Orchestrator risk-day (read-only)"}

    return router
