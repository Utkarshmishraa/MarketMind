"""T-3092 (owner 6 Nov 2026): the ONE order of new ideas: which ring on their own when many arrive at once. Pure.

It is an order to show them in, NOT a quality score: the evidence review of 6 Nov (local-data/reviews/2026-11-06-alert-review/
evidence.txt) found nothing that picks winners ahead of time (0 of 68 session tests pass correction), so the screen says
"shown first", never "best". Ready, verified first; next (T-3153, owner 6 Nov 2026) an option whose class measures cheap to
trade in config/friction_table.json, at or under idea_flow.low_cost_half_spread_pct: today NIFTY 0.158 % and BANKNIFTY 0.19 %,
not stocks 0.842 %, MIDCPNIFTY 2.838 % or FINNIFTY 3.501 % (the table decides, no name list here; it says what crossing the
spread costs, not that the idea wins); then the rest; last, labelled: a missed entry, corrected levels, an entry from
idea_flow.shown_last_from on. Never time order, strongest move, modelled expectancy, the with-the-day check or lowest premium.

Presentation only: it decides how loudly an idea arrives (alerts.yaml idea_flow), never whether it is listed, approvable or
sized. The weights are config (UNCALIBRATED).
"""
from __future__ import annotations

from datetime import datetime

INPUTS = ("priority", "verified", "low_cost", "shown_last")   # priority: owner 12 Nov 2026, the paper priority list
LATE_WORDS = "Shown last: entry late in the session"
MISSED_WORDS = "Shown last: missed entry"
CORRECTED_WORDS = "Shown last: corrected levels"


def rank_of(inputs: dict, weights: dict) -> float:
    """The sum of the weights of the inputs that hold. An input or weight that is missing counts nothing."""
    return float(sum(float(weights.get(name) or 0.0) for name in INPUTS if inputs.get(name)))


def _late(at, shown_last_from: str) -> bool:
    """Whether ``at`` (ISO or datetime) is at or after the configured time, IST, on the session owner's clock; unknown: no."""
    import shared.session
    from ideas.ideas.series import IST
    try:
        when = at if isinstance(at, datetime) else datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        local = when.astimezone(IST)
        limit = shared.session.resolve_time(shown_last_from, local.date())
    except (TypeError, ValueError):
        return False
    return limit is not None and local.time() >= limit


def shown_last_note(row: dict, at, shown_last_from: str) -> str:
    """The label of an idea pushed to the bottom, '' when it is not."""
    from ideas.ideas.messages import MISSED_DETAIL_KEY
    pay = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    detail = pay.get("detail") if isinstance(pay.get("detail"), dict) else {}
    if isinstance(detail.get(MISSED_DETAIL_KEY), dict):   # T-3110: a late entry alert is shown last, whatever else holds it
        return MISSED_WORDS
    if str(pay.get("event_type") or "").upper() == "LEVELS_CORRECTED":
        return CORRECTED_WORDS
    return LATE_WORDS if _late(at, shown_last_from) else ""


def low_cost(row: dict, limit: float) -> bool:
    """T-3153: the row is an option whose class's measured half-spread is at or under ``limit``. An unmeasured class: no."""
    from ideas.ideas.desk_action import _pay, kind_of
    from option_charges import class_half_spread
    if kind_of(row) != "OPTION":
        return False
    pay = _pay(row)
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    measured = class_half_spread(contract.get("underlying") or pay.get("symbol") or row.get("symbol"))
    return measured is not None and measured <= limit


def fired_stamp(row: dict, at, tier: str, flow: dict | None, verified: bool = False, priority: bool = False) -> dict:
    """T-3092: {tier, rank, inputs, note} stamped on an alert when it fires, so later sessions can measure them (no history
    of this existed, which is why 'verified' could not be measured). ``flow`` None (alerts.yaml invalid): the tier alone.
    ``priority`` (owner 12 Nov 2026): the idea's setup is on the night's paper priority list (ideas/ideas/priority_list.py):
    the one measured exception to "not a quality score", and it is labelled with its evidence wherever it shows."""
    if flow is None:
        return {"tier": tier}
    cheap = low_cost(row, flow["low_cost_half_spread_pct"])
    note = shown_last_note(row, at, flow["shown_last_from"])
    if cheap and note == LATE_WORDS:   # the 14:30 evidence is stock options; a late index call is the owner's own method (T-3147)
        note = ""
    inputs = {"priority": priority, "verified": verified, "low_cost": cheap, "shown_last": bool(note)}
    return {"tier": tier, "rank": rank_of(inputs, flow["rank_weights"]), "inputs": inputs, "note": note}


def fired_detail(row: dict, at, tier: str, flow: dict | None, verified: bool = False) -> dict:
    """What an alert stores when it fires: ``fired_stamp`` plus (T-3153) the idea's cost, for when its card has gone."""
    from ideas.ideas.desk_action import plan_cost
    cost = plan_cost(row)
    return {**fired_stamp(row, at, tier, flow, verified), **({"cost": cost} if cost else {})}
