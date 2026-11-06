"""T-3092 (owner 6 Nov 2026): the ONE order of new ideas: which ring on their own when many arrive at once. Pure.

It is an order to show them in, NOT a quality score: the evidence review of 6 Nov (local-data/reviews/2026-11-06-alert-review/
evidence.txt) found nothing that picks winners ahead of time (0 of 68 session tests pass correction), so the screen says
"shown first", never "best". Ready, verified first; index ideas next (n=17, thin, mainly spread and the owner's own record);
then the rest; last, labelled: a missed entry, corrected levels, an entry from idea_flow.shown_last_from on. Never time order,
strongest move, modelled expectancy, the with-the-day check or lowest premium.

Presentation only: it decides how loudly an idea arrives (alerts.yaml idea_flow), never whether it is listed, approvable or
sized. The weights are config (UNCALIBRATED).
"""
from __future__ import annotations

from datetime import datetime

INPUTS = ("verified", "index", "shown_last")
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


def fired_stamp(row: dict, at, tier: str, flow: dict | None, verified: bool = False) -> dict:
    """T-3092: {tier, rank, inputs, note} stamped on an alert when it fires, so later sessions can measure them (no history
    of this existed, which is why 'verified' could not be measured). ``flow`` None (alerts.yaml invalid): the tier alone."""
    from ideas.ideas.desk_action import INDEX_OPTION, asset_lane
    if flow is None:
        return {"tier": tier}
    note = shown_last_note(row, at, flow["shown_last_from"])
    inputs = {"verified": verified, "index": asset_lane(row) == INDEX_OPTION, "shown_last": bool(note)}
    return {"tier": tier, "rank": rank_of(inputs, flow["rank_weights"]), "inputs": inputs, "note": note}
