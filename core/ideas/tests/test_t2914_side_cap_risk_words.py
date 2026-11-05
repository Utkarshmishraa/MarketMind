"""T-2914 (research batch 6 Nov 2026, local-data/reviews/2026-11-06-research-batch.txt section 3): the same-side limit
does not keep the better ideas (the held-back ones did about as well), but it cuts the worst day hard (-70 R -> -7.5 R).
It stays a risk limit, and every place that names the hold says so in plain words: the held-back card, the Desk's
"why none is ready" count and Why no alert. Fixed facts, no clock, no Kite, no network, no orders. Each assertion fails
on the code before the change ("SIDE CAP: ...", "3-per-side limit full", "per-side limit full")."""
from __future__ import annotations

from ideas import why_quiet as wq
from ideas.ideas import desk_action, direction_arbiter as da

NOTE = "a risk limit (it cuts the worst day), not a quality filter"


def test_the_held_back_card_says_risk_limit_not_quality_filter():
    fact = da.side_cap_fact(True, 3, 3, 1)
    assert fact["label"] == ("Information only: held back by the same-side limit (3 bullish option ideas already "
                             f"open, limit 3): {NOTE}.")
    assert fact["reason"] == "SIDE_CAP" and fact["capped"] is True                 # the rule itself is unchanged
    assert "quality" not in da.side_cap_fact(False, 2, 3, 1)["label"]               # a free slot says nothing of it


def test_the_desk_reason_and_counts_name_it_a_risk_limit():
    item = {"status": "PENDING_APPROVAL", "payload": {"idea_id": "x", "kind": "OPTION", "event_type": "IDEA"},
            desk_action.SIDE_CAP_NOW: da.side_cap_fact(True, 3, 3, -1)}
    assert desk_action.side_cap_reason(item) == f"Information only: held back by the same-side limit (3 per side): {NOTE}"
    assert desk_action.NOT_READY_WORDS["side_cap"] == wq.REASON_WORDS["side_cap"] == (
        "same-side limit full, a risk limit that cuts the worst day, not a quality filter")
    unread = {**item, desk_action.SIDE_CAP_NOW: {"capped": True, "unreadable": True}}
    assert desk_action.side_cap_reason(unread) == "Information only: the per-side limit could not be checked"
