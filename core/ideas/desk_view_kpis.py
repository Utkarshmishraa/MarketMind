"""T-3266 round 2 (owner 8 Nov 2026: "more informative, not less"): the Desk view's one KPI line and its index line.

KPI line, numbers only: Ready N · Alerts today N · Not alerted N · Open positions N · Open risk ₹X · NIFTY day. Every
figure comes from what the view already holds: its rows, the monitor build (alert statistics, open positions with their
risk at the stop) and the last index answer the ideas service already read (market_client.last_indices: the NIFTY
context source reads it every pass), so the Desk makes no read of its own for them. The owner's own figures (open
positions, open risk) carry ``source: PERSONAL`` and are stripped for anyone else (lib/owner-private.mjs).

Index line: NIFTY 50 and BANK NIFTY with the last price, the change in points and percent, the day's direction (the
sign of the change: up / down / flat at exactly zero; no threshold is assumed) and, off-market, the close time. An
answer that could not be read says so with its reason. Pure: no I/O, no clock.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ideas.ideas.series import IST
from shared.contracts.money import rupees
from shared.contracts.numeric import finite_number as _num

INDEX_LINE = (("NIFTY", "NIFTY 50"), ("BANKNIFTY", "BANK NIFTY"))   # the two index rows the Desk shows, in this order


def _stamp(value: Any) -> str | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(IST)
    except (TypeError, ValueError):
        return None
    return f"{at.day} {at:%b %H:%M}"


def direction(change: Any) -> str | None:
    v = _num(change)
    return None if v is None else "up" if v > 0 else "down" if v < 0 else "flat"


def index_rows(indices: Any) -> tuple[list[dict], dict]:
    """The index line's rows and its part state ("could not be read" with the reason when there is no answer)."""
    if not isinstance(indices, dict):
        return [], {"state": "error", "reason": "the index prices have not been read since the service started"}
    if not isinstance(indices.get("indices"), list) or not indices["indices"]:
        return [], {"state": "error", "reason": str(indices.get("detail") or "no index rows in the last answer")}
    closed = not str(indices.get("source") or "").upper().endswith("_LIVE")
    by = {str(r.get("symbol") or "").upper(): r for r in indices["indices"] if isinstance(r, dict)}
    rows = []
    for symbol, name in INDEX_LINE:
        r = by.get(symbol)
        if r is None:
            rows.append({"key": symbol, "label": name, "value": "price could not be read: not in the last answer"})
            continue
        last, change, pct = _num(r.get("last")), _num(r.get("change")), _num(r.get("percent_change"))
        parts = [f"{last:,.2f}" if last is not None else "price could not be read",
                 f"{change:+,.2f} ({pct:+.2f}%)" if change is not None and pct is not None else None,
                 direction(change),
                 f"close {_stamp(r.get('timestamp'))}" if closed and _stamp(r.get("timestamp")) else None]
        rows.append({"key": symbol, "label": name, "value": " · ".join(p for p in parts if p), "direction": direction(change)})
    return rows, {"state": "ok"}


def _risk_at_stop(row: dict) -> float | None:
    now = row.get("risk_now") if isinstance(row.get("risk_now"), dict) else {}
    sizing = row.get("sizing") if isinstance(row.get("sizing"), dict) else {}
    for value in (now.get("risk_at_stop"), now.get("gross_at_stop"), sizing.get("risk_at_stop")):
        v = _num(value)
        if v is not None:
            return abs(v)
    return None


def kpis(result: dict, rows: list[dict], index: list[dict]) -> list[dict]:
    """The KPI line: [{key, label, value[, source]}], numbers only."""
    ideas = [r for r in rows if r.get("kind") == "idea"]
    stats = result.get("alert_stats") if isinstance(result.get("alert_stats"), dict) else {}
    active = result.get("active")
    out = [{"key": "ready", "label": "Ready", "value": str(sum(1 for r in ideas if r["status"] == "Ready"))},
           {"key": "alerts", "label": "Alerts today",
            "value": str(int(stats["total"])) if _num(stats.get("total")) is not None else "could not be read"},
           {"key": "not_alerted", "label": "Not alerted", "value": str(sum(1 for r in ideas if r["status"] != "Ready"))}]
    if isinstance(active, list):
        open_rows = [r for r in active if isinstance(r, dict) and not r.get("closing")]
        risks = [_risk_at_stop(r) for r in open_rows]
        known = [v for v in risks if v is not None]
        risk = rupees(sum(known)) if known else ("₹0" if not open_rows else "could not be read")
        if open_rows and len(known) < len(open_rows):
            risk = f"{risk} ({len(open_rows) - len(known)} without a stop figure)"
        out += [{"key": "positions", "label": "Open positions", "value": str(len(open_rows)), "source": "PERSONAL"},
                {"key": "risk", "label": "Open risk", "value": risk, "source": "PERSONAL"}]
    else:
        out += [{"key": "positions", "label": "Open positions", "value": "could not be read", "source": "PERSONAL"}]
    nifty = next((r for r in index if r["key"] == "NIFTY"), None)
    if nifty is not None:
        pct = nifty["value"].split("(")[1].split(")")[0] if "(" in nifty["value"] else None
        out.append({"key": "nifty", "label": "NIFTY day",
                    "value": " ".join(p for p in (nifty.get("direction"), pct) if p) or nifty["value"]})
    else:
        out.append({"key": "nifty", "label": "NIFTY day", "value": "could not be read"})
    return out
