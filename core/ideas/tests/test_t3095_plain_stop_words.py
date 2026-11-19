"""T-3095: the sentences a trader reads say "rule stop on the underlying", never "invalidation" (owner 6 Nov: plain words,
core/web/lib/ui-core/plain-words.js ruleStopOn). The stored codes and field names keep their names."""
from __future__ import annotations

from ideas.ideas import store_schema as store
from ideas.outcome_records import STATES
from shared.contracts.notify_format import format_message


def test_a_cancelled_idea_says_its_stop():
    assert store.CANCELLED_REASON == "the underlying closed beyond the idea's stop before the entry traded"


def test_a_notification_names_the_rule_stop():
    text = format_message({"event_timestamp": "2026-10-05T11:00:00+05:30",
                           "setup": {"invalidation": 22350, "underlying_invalidation": 22300}})
    assert "Rule stop: 22350" in text and "Rule stop on the underlying: 22300" in text
    assert "nvalidation" not in text


def test_the_outcome_state_words_are_plain():
    assert STATES["INVALIDATED_BEFORE_ENTRY"] == "cancelled before entry"
