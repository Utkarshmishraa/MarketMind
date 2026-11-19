"""T-3919 (17 Nov 2026 click audit: Buy MIDCPNIFTY NOV 14375 CE showed three stops: the Ideas card 111.20; the quick view
"RULE STOP AT ENTRY 87.25 · RULE STOP NOW 111.20 (trailed)"; the closed trade file "Stop 87.25", R worked out on 87.25).

Root cause: the idea held ONE stop (111.20, never trailed). The Tracker worked out its own rule stop for the owner's
fill (87.25) and kept it as the leg's stop at entry; following the idea's signal then tightened the stop in force to
111.20, which every reader showed as a trailed stop (current stop != stop at entry) although the idea's stop had not
moved, and trade R stayed measured from 87.25.

Fixed: a leg entered on an idea (the signal was out before the leg opened, the idea's stop has not moved since, the leg
is still on its own entry stop) takes the idea's stop as its stop at entry at the first follow; "trailed" is said only
once the idea's stop moves. The Tracker's own rule stop is kept for audit. A signal that came after the entry, or an
idea whose stop had already moved, changes the stop in force as before and never the stop at entry.

The T-2792 fixture leg (bought at 51.00, the Tracker's own rule stop 42.00); mocked server and ideas service, fixed
clock; SIMULATED prices, no Kite, no orders."""
from __future__ import annotations

from datetime import timedelta

from trades.signal_levels import LEVELS_UPDATED
from trades.tests.test_personal_trades import NOW
from trades.tests.test_t2792_follow_signal_levels import SIGNAL_AT, of, poll, setup, view  # noqa: F401

IDEA_STOP = 46.0   # the idea's one stop: tighter than the Tracker's own rule stop for the owner's fill (42.00)


def test_a_leg_entered_on_an_idea_takes_the_ideas_stop_and_is_not_called_trailed(setup):
    tracker, upstream = setup
    upstream.plan = {"stop": IDEA_STOP, "targets": [60.0, 65.0, 72.0]}
    poll(tracker, upstream, NOW)
    item = view(tracker)
    mia = item["level_sources"]["mia"]
    # old code: initial_stop 42.0, stop 46.0, trailed True ("RULE STOP AT ENTRY 42 · RULE STOP NOW 46 (trailed)")
    assert (mia["initial_stop"], mia["stop"], mia["trailed"]) == (IDEA_STOP, IDEA_STOP, False)
    assert item["levels"]["stop"] == IDEA_STOP and item["levels"]["current_stop"] == IDEA_STOP
    assert item["level_sources"]["in_force"]["stop"] == IDEA_STOP
    [event] = of(tracker, LEVELS_UPDATED)
    assert event["summary"] == ("Stop updated 10:00 · stop is the idea's 46.00 (the rule stop for your own entry "
                                "was 42.00)")
    stored = tracker._stored_open()
    pos = next(iter(stored.values()))
    assert pos["levels_at_entry"]["stop"] == IDEA_STOP             # the trade file's stop and trade R read this
    assert pos["levels_before_signal"]["stop"] == 42.0             # the Tracker's own rule stop, kept for audit


def test_trailed_is_said_once_the_ideas_own_stop_moves(setup):
    tracker, upstream = setup
    upstream.plan = {"stop": IDEA_STOP, "targets": [60.0, 65.0, 72.0]}
    poll(tracker, upstream, NOW)
    upstream.plan = {"stop": 48.0, "targets": [60.0, 65.0, 72.0]}  # the idea trailed its stop
    poll(tracker, upstream, NOW + timedelta(minutes=1))
    mia = view(tracker)["level_sources"]["mia"]
    assert (mia["initial_stop"], mia["stop"], mia["trailed"]) == (IDEA_STOP, 48.0, True)
    assert of(tracker, LEVELS_UPDATED)[-1]["summary"] == "Stop updated 10:01 · stop 46.00 → 48.00"


def test_a_signal_that_came_after_the_entry_never_rewrites_the_stop_at_entry(setup, monkeypatch):
    import trades.tests.test_t2792_follow_signal_levels as fixture
    tracker, upstream = setup
    monkeypatch.setattr(fixture, "SIGNAL_AT", (NOW + timedelta(minutes=30)).isoformat())   # the idea is newer than the leg
    upstream.plan = {"stop": IDEA_STOP, "targets": [60.0, 65.0, 72.0]}
    poll(tracker, upstream, NOW)
    mia = view(tracker)["level_sources"]["mia"]
    assert (mia["initial_stop"], mia["stop"], mia["trailed"]) == (42.0, IDEA_STOP, True)   # as before: its own entry stop
    assert of(tracker, LEVELS_UPDATED)[-1]["summary"] == "Stop updated 10:00 · stop 42.00 → 46.00"
