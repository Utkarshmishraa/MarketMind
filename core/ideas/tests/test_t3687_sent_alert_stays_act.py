"""T-3687 (owner 16 Nov 2026): once an option or stock alert was SENT to the owner, its Desk row stays in Act until its
own exit (stop, target, invalidation, contract expiry, end of session). The 30-minute approval window applies only while
the alert is not yet sent. Fixed instants, SIMULATED contracts and quotes, a real ideas store. Each test fails on the
code before T-3687:

1. (superseded by T-3825, owner 17 Nov 2026: "alert banner and act now are not matching ?") a sent alert that cannot
   be taken now (premium past the chase limit, data gone) leaves Act now at once: Missed with why, or its own status,
   in Watch (tests/test_t3825_needs_you.py; a sent alert confirming again still stays in Act, test_t3702);
2. a sent lane alert's inbox row lapsed 30 min after it reached the inbox (live 16 Nov: MIDCPNIFTY26NOV14275PE reached
   the inbox 12:56, was sent 13:20 and was marked Expired 13:26 "age (30 min after ...)").
"""
from __future__ import annotations

import pytest

from ideas import desk_view
from ideas.ideas import desk_action, monitor, monitor_cards
from ideas.tests.test_t3554_alert_lifecycle_followups import (SESSION, _lane_alert, _pass, _row, at,
                                                               lifecycle_cfg, store)  # noqa: F401 - pytest fixtures

MONITORING = monitor.load_monitoring()


def _ready(store, ev: str, first: str = "10:02:00", second: str = "10:02:12") -> None:
    _pass(store, ev, 10.2, at(first))
    assert _pass(store, ev, 10.3, at(second)) == {"READY": 1}


def _inbox_at(store, ev: str, hhmmss: str) -> None:
    """Pin when the row reached the inbox (the store stamps the wall clock): the approval window counts from it."""
    with store.connect() as conn:
        conn.execute("UPDATE notification_inbox SET received_at=? WHERE event_id=?", (at(hhmmss).isoformat(), ev))
    assert store.inbox.get(ev)["received_at"] == at(hhmmss).isoformat()


def _desk_row(store, ev: str, ltp, now) -> dict:
    item = _row(store, ev, ltp, now)
    with pytest.MonkeyPatch.context() as mp:   # the Desk's rule on this pass's fixed clock, never the wall clock
        mp.setattr("ideas.clock.now", lambda tz=None: now)
        desk_action.stamp({"items": [item]}, {})
    monitor_cards._stamp_lifecycle(store, {"items": [item]}, SESSION)
    return desk_view.idea_row(item, "items")


def test_a_sent_alert_through_its_stop_leaves_act_with_its_words(store):
    ev = _lane_alert(store)
    _ready(store, ev)
    assert _pass(store, ev, 7.5, at("10:08:00")) == {"NO_LONGER_TAKEABLE": 1}
    row = _desk_row(store, ev, 7.5, at("10:08:10"))
    assert row["band"] == desk_view.WATCH, "T-3687 code: a card that cannot be taken stayed in Act now"
    assert row["status"] == "No longer takeable"   # through the stop: not a miss (a chase is, tests/test_t3825)
    assert "No longer takeable since 10:08" in row["why"], "the line still says not to enter fresh"


def test_a_sent_alert_with_data_unavailable_waits_in_watch_labelled(store):
    ev = _lane_alert(store)
    _ready(store, ev)
    _pass(store, ev, None, at("10:05:00"))
    row = _desk_row(store, ev, None, at("10:05:10"))
    assert row["band"] == desk_view.WATCH and row["status"] == "Data unavailable"


def test_a_never_sent_idea_stays_out_of_act():
    item = {"event_id": "e1", "category": "OPTION_IDEA", "desk_action": "WATCH",
            "payload": {"idea_id": "I-1", "event_type": "NEW_IDEA"},
            "lifecycle": {"state": "NOT_CONFIRMED", "words": "Never became ready", "sent_at": None}}
    row = desk_view.idea_row(item, "items")
    assert row["band"] == desk_view.WATCH and row["status"] == "Not alerted"


def test_a_sent_alert_does_not_lapse_by_age_only_at_its_own_exit_or_the_session_end(store):
    ev = _lane_alert(store)
    _inbox_at(store, ev, "10:01:08")     # reached the inbox for the 10:01 candle: the old window ended 10:31:08
    _ready(store, ev, "10:20:00", "10:20:12")   # sent 10:20, as live: the 30 min ran from the inbox time
    assert monitor.sweep(store, at("10:40:00"), cfg=MONITORING) == [], \
        "old code: lapsed 'age (30 min after the new idea alert reached the inbox ...)' though sent at 10:20"
    assert store.inbox.get(ev)["status"] == monitor.PENDING
    assert monitor.check_before_approval(store, ev, at("14:00:00")) is None
    assert monitor.sweep(store, at("15:45:00"), cfg=MONITORING) == [(ev, "end of session")]


def test_an_unsent_item_keeps_the_30_minute_window(store):
    ev = _lane_alert(store)
    _inbox_at(store, ev, "10:01:08")
    assert monitor.sweep(store, at("10:31:00"), cfg=MONITORING) == []
    [(lapsed, reason)] = monitor.sweep(store, at("10:40:00"), cfg=MONITORING)
    assert lapsed == ev and reason.startswith("age (30 min after")
