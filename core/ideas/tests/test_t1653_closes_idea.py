"""T-1653: one rule decides "this event ends the idea" (shared.contracts.event_kinds.closes_idea), and every reader
answers the same for the same event. Before, the readers each spelled the rule: the review / store / outcomes copies
closed on any TARGET_* with `final`, the replay check on ANY event with `final`, the messages copy only on TARGET_*_HIT."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from shared.contracts.event_kinds import closes_idea
from ideas import session_outcomes
from ideas.ideas import messages, review, store_rows
from ideas.ideas.lifecycle import IdeaEvent

AT = datetime(2026, 10, 30, 4, 30, tzinfo=timezone.utc)
CASES = [
    ("TARGET_HIT", False, True), ("STOP_HIT", False, True), ("TRAILING_STOP_HIT", False, True),
    ("TIME_EXIT", False, True), ("EXPIRY_EXIT", False, True),
    ("TARGET_2_HIT", True, True), ("TARGET_1_HIT", False, False),
    ("STOP_MOVED", True, False),            # a non-target event that happens to carry `final`
    ("TARGET_APPROACHING", True, False),    # a TARGET_ kind that is not a hit
]


def _readers(kind: str, final: bool) -> dict[str, bool]:
    detail = {"final": final}
    as_dict = {"type": kind, "at": AT.isoformat(), "detail": detail}
    return {
        "closes_idea": closes_idea(kind, final),
        "messages.is_final": messages.is_final(IdeaEvent("e1", "i1", kind, AT, 100.0, detail)),
        "review._closing_event": review._closing_event({"events": [as_dict]}) is not None,
        # an entry stage after the idea ended starts a second lifecycle; not after a non-closing event
        "store_rows.second_lifecycle_start": store_rows.second_lifecycle_start([(kind, "e1", final), ("IDEA", "e2", False)]) == 1,
        "session_outcomes._closing_event": session_outcomes._closing_event([as_dict], AT.isoformat()) is not None,
    }


@pytest.mark.parametrize("kind,final,expected", CASES)
def test_every_reader_agrees_with_the_one_rule(kind, final, expected):
    answers = _readers(kind, final)
    assert answers == {name: expected for name in answers}
