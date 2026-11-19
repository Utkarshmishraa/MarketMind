"""Owner 26 Oct 2026 (in session): every OPTION idea family is paper only while option ideas are rebuilt.

Option ideas (every family: STAGED_BREAKOUT / STAGED_BREAKDOWN, INTRADAY_BREAKOUT / INTRADAY_BREAKDOWN, BREAKOUT,
PULLBACK, ...) are still generated, stored and tracked as paper outcomes, but they raise no alert (no sound, no banner),
are never in Ready to take (T-2111: they are Watch only) and cannot be approved. Stock ideas and the user's own position alerts
(stop / target / trail / exit of a taken trade) are unchanged.

17 Nov 2026: one options lane source can be in paper mode alone (``mode: paper`` in its config block, option_lane/watch.py
PAPER_MODE: the index breakout / breakdown watch starts there). Its decisions that pass every check are recorded as the
lane's ideas (paper ledger, lane log) with ``mode: paper`` in their lane facts and the idea silent (notify false, reason
LANE_SILENT), so its later events never reach the inbox either; this module labels them too (LANE_LABEL, LANE_REASON):
the same row label, no alert fact (alerts/facts.from_inbox), never Ready, never approvable.

The global switch is ``OPTION_PAPER_ONLY`` (environment of the decisions service), OFF unless set to a true word (owner 27 Oct). It lives in
code, not shared config, so it can change in a one-service hotfix. docs/OPERATIONS.md says how to turn it off.
"""
from __future__ import annotations

import os

ENV = "OPTION_PAPER_ONLY"
LABEL = "PAPER ONLY"
REASON = "Paper only: option ideas are being rebuilt; no option idea can be approved until a family proves itself"
_OFF = {"0", "false", "no", "off"}
LANE_LABEL = "Paper"
LANE_REASON = "Paper: this rule is being measured before it alerts"
LANE_SILENT = "lane_paper"   # the idea's silent reason (Idea.silent_reasons["*"]) of a lane source in paper mode
LANE_MODE = "paper"          # = option_lane.watch.PAPER_MODE: the lane facts' ``mode`` of such a row
# T-4012 (19 Nov 2026 scorecard: 57 % of lane decisions were refused or missed and carried no levels, so no refusal could
# be tested): a setup the lane REFUSED (spread, open interest, depth, volume, quality, a full list or cap) is stored as a
# silent paper idea at the levels it would have had (option_lane/refused_paper.py), labelled and scored by the paper
# ledger under its own provenance (session_outcomes.REFUSED_PAPER: in no live total), never an alert
REFUSED_LABEL = "Refused (paper)"
REFUSED_SILENT = "lane_refused"   # the idea's silent reason (Idea.silent_reasons["*"]; its ``why`` is the refusal in words)
GROUP, LANE_GROUP = "paper_only", "paper"   # the Desk's why-none groups (desk_action.NOT_READY_WORDS)


def enabled() -> bool:
    """The switch, read on every call (OFF by default since 27 Oct; a non-false word turns it on)."""
    # owner 27 Oct 09:35 IST: option alerts back on (OFF by default) although R-111/R-112/R-113/T-2038 found no edge
    return str(os.environ.get(ENV, "false")).strip().lower() not in _OFF


def is_option_idea(item: dict) -> bool:
    """An option IDEA row (category OPTION_IDEA, or an idea payload of kind OPTION); never a taken trade's row."""
    if not isinstance(item, dict) or item.get("category") in ("TRADE", "PERSONAL_TRADE"):
        return False
    pay = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    if item.get("category") == "OPTION_IDEA":
        return True
    # an inbox row carries the idea in its payload; an idea row (GET /api/ideas/list) is the idea itself
    return any(str(row.get("kind") or "").upper() == "OPTION" and bool(row.get("idea_id")) for row in (pay, item))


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


def _global(item: dict) -> bool:
    return enabled() and is_option_idea(item)


def applies(item: dict) -> bool:
    """True when this row is held to paper only now (the global switch, or its lane source in paper mode)."""
    return _global(item) or lane_paper(item)


def reason(item: dict) -> str:
    """The row's paper reason: a refused setup's own (its refusal in words), else the global switch's while it is on,
    else its lane source's."""
    if refused_paper(item):
        return f"{REFUSED_LABEL}: {item['silent_reasons']['*'].get('why') or 'refused by the lane'}"
    return REASON if _global(item) else LANE_REASON


def group(item: dict) -> str:
    """The row's why-none group: GROUP (the global switch) or LANE_GROUP (a lane source in paper mode)."""
    return GROUP if _global(item) else LANE_GROUP


def stamp(item: dict) -> dict:
    """Label a paper-only row in place (every list and detail read carries it); a no-op for other rows."""
    if applies(item):
        item["paper_only"] = {"label": REFUSED_LABEL if refused_paper(item) else LABEL if _global(item) else LANE_LABEL,
                              "reason": reason(item)}
    return item


def stamp_all(items: list) -> list:
    """Label every paper-only row of a list read (the Desk's ideas, inbox and history reads), so no option idea shows
    in Ready to take on any read; returns ``items``."""
    for item in items:
        stamp(item)
    return items
