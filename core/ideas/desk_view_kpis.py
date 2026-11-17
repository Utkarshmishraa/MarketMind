"""T-3266 round 2 (owner 8 Nov 2026: "more informative, not less"): the Desk view's one KPI line.

KPI line, numbers only: Act now N · Not ready N · Alerts sent today N (T-3825; T-3812: "Not alerted" read as a missed alert),
from what the view already holds (its rows and the monitor build's alert statistics), so the Desk makes no read of its own for them. Owner 10 Nov 2026 ("show each fact
once"): open positions and open risk are on Trades, NIFTY and BANK NIFTY are the header ticker's; the Desk repeats none
of them. Pure: no I/O, no clock.
"""
from __future__ import annotations

from shared.contracts.numeric import finite_number as _num


def kpis(result: dict, rows: list[dict]) -> list[dict]:
    """The KPI line: [{key, label, value, title}], numbers only; ``title`` says what each number counts.
    T-3825 (owner 17 Nov 2026: "Ready 13" beside "Act now 18" did not add up): Act now = the rows of the Act now group
    below (ideas you can take now and alerts that need you now; ideas/alerts/needs_you.py); Not ready = the ideas in
    Watch or Info (missed, held, blocked, confirming, watch); Alerts sent today = every alert of the day's record,
    including ended ones and alerts on your own trades."""
    ideas = [r for r in rows if r.get("kind") == "idea"]
    stats = result.get("alert_stats") if isinstance(result.get("alert_stats"), dict) else {}
    return [{"key": "act", "label": "Act now", "value": str(sum(1 for r in rows if r.get("band") == "act")),
             "title": "Ideas you can take now and alerts that need you now: the Act now group below"},
            {"key": "not_ready", "label": "Not ready", "value": str(sum(1 for r in ideas if r.get("band") != "act")),
             "title": "Ideas you cannot take now (missed, held, confirming, blocked or watching): under Watch and Info"},
            {"key": "alerts", "label": "Alerts sent today",
             "value": str(int(stats["total"])) if _num(stats.get("total")) is not None else "could not be read",
             "title": "Every alert sent today, ideas and your trades, ended ones included: the bell lists them"}]
