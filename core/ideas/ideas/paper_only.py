"""A row of an options lane source in paper mode is held to paper: recorded, labelled, never alerted, never Ready, never approvable.

17 Nov 2026: one options lane source can be in paper mode alone (``mode: paper`` in its config block,
option_lane/watch.py PAPER_MODE: the index breakout / breakdown watch starts there). Its decisions that pass every check are
recorded as the lane's ideas (paper ledger, lane log) with ``mode: paper`` in their lane facts and the idea silent (notify
false, reason LANE_SILENT), so its later events never reach the inbox either; this module labels them (LANE_LABEL,
LANE_REASON): the same row label, no alert fact (alerts/facts.from_inbox), never Ready, never approvable.

T-3744 / F-23 (owner rule 6 Nov 2026: no count and no switch hides an idea; D-006): the global environment switch
``OPTION_PAPER_ONLY`` (owner 26 Oct, off since 27 Oct) is DELETED. A lane source's paper mode is a visible, labelled
config value of that source; no environment variable can change what alerts (tests/ops guard: test_t3744_no_hidden_alert_switch).
"""
from __future__ import annotations

LANE_LABEL = "Paper"
LANE_REASON = "Paper: this rule is being measured before it alerts"
LANE_SILENT = "lane_paper"   # the idea's silent reason (Idea.silent_reasons["*"]) of a lane source in paper mode
LANE_MODE = "paper"          # = option_lane.watch.PAPER_MODE: the lane facts' ``mode`` of such a row
# Owner 11 Dec 2026 ("I want both ideas, index and stocks"): a stock shock held to paper (no studied edge) also tells the
# owner as a watch notice with the stock's own entry, stop and targets (option_lane/paper.watch_plan), followed on the
# cash price by option_lane/watch_follow.py. Never a buy call.
WATCH_LABEL = "Watch only, not a buy call"
WATCH_EVENT = "STOCK_WATCH"
# T-4012 (19 Nov 2026 scorecard: 57 % of lane decisions were refused or missed and carried no levels, so no refusal could
# be tested): a setup the lane REFUSED (spread, open interest, depth, volume, quality, a full list or cap) is stored as a
# silent paper idea at the levels it would have had (option_lane/refused_paper.py), labelled and scored by the paper
# ledger under its own provenance (session_outcomes.REFUSED_PAPER: in no live total), never an alert
REFUSED_LABEL = "Refused (paper)"
REFUSED_SILENT = "lane_refused"   # the idea's silent reason (Idea.silent_reasons["*"]; its ``why`` is the refusal in words)
LANE_GROUP = "paper"         # the Desk's why-none group (desk_action.NOT_READY_WORDS)


def refused_paper(item: dict) -> bool:
    """A setup the lane refused, kept as a silent paper idea for the paper ledger (REFUSED_SILENT)."""
    silent = item.get("silent_reasons") if isinstance(item, dict) and isinstance(item.get("silent_reasons"), dict) else {}
    return isinstance(silent.get("*"), dict) and silent["*"].get("reason") == REFUSED_SILENT


def lane_paper(item: dict) -> bool:
    """A row of an options lane source in paper mode: an inbox row whose lane facts say ``mode: paper``, or the idea
    itself (silent with LANE_SILENT)."""
    if not isinstance(item, dict) or item.get("category") in ("TRADE", "PERSONAL_TRADE"):
        return False
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    lane = pay.get("option_lane")
    if isinstance(lane, dict) and lane.get("mode") == LANE_MODE:
        return True
    silent = item.get("silent_reasons") if isinstance(item.get("silent_reasons"), dict) else {}
    return isinstance(silent.get("*"), dict) and silent["*"].get("reason") in (LANE_SILENT, REFUSED_SILENT)


def applies(item: dict) -> bool:
    """True when this row is held to paper only: its lane source is in paper mode."""
    return lane_paper(item)


def reason(item: dict) -> str:
    """The row's paper reason: a refused setup's own (its refusal in words), else its lane source's."""
    if refused_paper(item):
        return f"{REFUSED_LABEL}: {item['silent_reasons']['*'].get('why') or 'refused by the lane'}"
    return LANE_REASON


def group(item: dict) -> str:
    """The row's why-none group."""
    return LANE_GROUP


def stamp(item: dict) -> dict:
    """Label a paper row in place (every list and detail read carries it); a no-op for other rows."""
    if applies(item):
        item["paper_only"] = {"label": REFUSED_LABEL if refused_paper(item) else LANE_LABEL, "reason": reason(item)}
    return item


def stamp_all(items: list) -> list:
    """Label every paper row of a list read (the Desk's ideas, inbox and history reads), so no paper row shows in Ready to
    take on any read; returns ``items``."""
    for item in items:
        stamp(item)
    return items
