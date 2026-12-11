"""T-3266 round 2 (owner 8 Nov 2026: "more informative, not less"): the Desk view's one KPI line.

KPI line, numbers only: Take now N · Running N · Not ready N · Alerts sent today N (T-3825; T-3812: "Not alerted" read
as a missed alert), from what the view already holds (its rows and the monitor build's alert statistics), so the Desk
makes no read of its own for them. Owner 10 Nov 2026 ("show each fact once"): open positions and open risk are on
Trades, NIFTY and BANK NIFTY are the header ticker's; the Desk repeats none of them. Pure: no I/O, no clock.
"""
from __future__ import annotations

from ideas.alerts import needs_you
from shared.contracts.numeric import finite_number as _num


def kpis(result: dict, rows: list[dict], held: int | None = None) -> list[dict]:
    """The KPI line: [{key, label, value, title}], numbers only; ``title`` says what each number counts.
    T-3825 (owner 17 Nov 2026: "Ready 13" beside "Act now 18" did not add up): the two parts of the Act now group
    (ideas/alerts/needs_you.py): Take now = what needs you now (the banner and the header's alert count say the same
    number); Running = sent earlier, kept until its own exit (T-3687), no new entry now; Not ready = the ideas under
    Watch and Info; Alerts sent today = every alert of the day's record, ended ones and your trades included."""
    act = [r for r in rows if r.get("band") == "act"]
    stats = result.get("alert_stats") if isinstance(result.get("alert_stats"), dict) else {}
    band = lambda name: str(sum(1 for r in rows if r.get("band") == name))  # noqa: E731
    # T-3825 reopened (live 19 Nov 2026: 'Not ready 0' above 'Watch 45' and 'Info 39'; 'Alerts sent today 35' while the
    # alerts panel said 'Today, by time (11)' and the delivery record 22): each number is named for what it counts. Watch
    # and Info are the two groups below, row for row (was 'Not ready': only their idea rows); the day's count is every
    # alert and update recorded, which is neither the panel's open alerts nor the messages delivered, and says so.
    total, refused = _num(stats.get("total")), _num(stats.get("not_offered"))
    # T-4186 (live 19 Nov 2026: 'Alerts sent today 213' equalled the System page's 'Not alerted 213'): the day's record held
    # every notice of a setup not offered; those are their own figure, so the alerts and updates figure counts only real ones
    alerts = total - refused if total is not None and refused is not None else total
    figures = [{"key": "take", "label": "Take now", "value": str(sum(1 for r in act if r.get("part") == needs_you.TAKE)),
             "title": "Ideas you can take now and alerts that need you now: the first part of Act now"},
            {"key": "running", "label": "Running", "value": str(sum(1 for r in act if r.get("part") == needs_you.RUNNING)),
             "title": "Sent earlier and kept until its own exit, no new entry now: the second part of Act now"},
            {"key": "watch", "label": "Watch", "value": band("watch"),
             "title": "Every row under Watch, all kinds: ideas not ready yet, index levels, watch-list names and "
                      "strategies being measured"},
            {"key": "info", "label": "Info", "value": band("info"),
             "title": "Every row under Info, all kinds: today's setups that ended, were missed or were not alerted, "
                      "crossed watch-list names, holding reviews and notices"},
            {"key": "alerts", "label": "Alerts and updates recorded today",
             "value": str(int(alerts)) if alerts is not None else "could not be read",
             "title": "Every alert and update recorded today: new ideas, their later updates and results, and alerts on "
                      "your trades, ended ones included; not the notices of setups not offered (counted apart). The "
                      "alerts panel lists only the alerts still open; the delivery record counts the messages sent to "
                      "your devices"}]
    if held is None:
        if refused is not None:
            figures.append({"key": "not_offered", "label": "Not offered today", "value": str(int(refused)),
                            "title": "Setups the options lane looked at today and did not offer, each with its reason: "
                                     "the Not offered rows under Info"})
        return figures
    figures.append({"key": "held", "label": "Held back", "value": str(held),
                    "title": "Paper, trial and not offered setups: never takeable, so not listed here. Their results "
                             "are on Research, Paper"})
    return figures
