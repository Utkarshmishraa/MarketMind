"""T-3266 round 2 (owner 8 Nov 2026: "more informative, not less"): the Desk view's one KPI line.

KPI line, numbers only: Ready N · Alerts today N · Not ready N (T-3812: was "Not alerted", read as a missed alert),
from what the view already holds (its rows and the monitor build's alert statistics), so the Desk makes no read of its own for them. Owner 10 Nov 2026 ("show each fact
once"): open positions and open risk are on Trades, NIFTY and BANK NIFTY are the header ticker's; the Desk repeats none
of them. Pure: no I/O, no clock.
"""
from __future__ import annotations

from shared.contracts.numeric import finite_number as _num


def kpis(result: dict, rows: list[dict]) -> list[dict]:
    """The KPI line: [{key, label, value}], numbers only."""
    ideas = [r for r in rows if r.get("kind") == "idea"]
    stats = result.get("alert_stats") if isinstance(result.get("alert_stats"), dict) else {}
    return [{"key": "ready", "label": "Ready", "value": str(sum(1 for r in ideas if r["status"] == "Ready"))},
            {"key": "alerts", "label": "Alerts today",
             "value": str(int(stats["total"])) if _num(stats.get("total")) is not None else "could not be read"},
            {"key": "not_alerted", "label": "Not ready", "value": str(sum(1 for r in ideas if r["status"] != "Ready"))}]
