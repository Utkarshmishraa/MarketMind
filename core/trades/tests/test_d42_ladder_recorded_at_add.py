"""D-42 (owner 21 Nov 2026, recommendation (a), RECORDING ONLY): after an add the leg keeps the first entry's ladder, and the
add's own event (POSITION_ADDED) records the ladder at that moment: target, stop, average and quantity, so a later study
can decide how an add should move it. Nothing is re-anchored: the targets and the stop at entry stay the first entry's.
Fixed clock, mocked server, SIMULATED positions (the T-2844 add flow). Fails on the old code: the event has no ladder."""
from __future__ import annotations

from datetime import timedelta

from trades.tests.test_t400_alerts import NOW, env, fill, open_b, poll, row  # noqa: F401


def test_an_add_records_the_ladder_at_that_moment_and_keeps_the_first_entry_ladder(env):
    tracker, up = env
    open_b(up, ltp=121.5)
    poll(tracker, up, NOW)
    before = tracker.positions(NOW)["items"][0]["levels"]
    up.rows = [row(130, 135.0, avg=125.0)]
    up.fills.append(fill("BUY", 140.0, NOW + timedelta(minutes=1), "b2"))
    poll(tracker, up, NOW + timedelta(minutes=1))
    poll(tracker, up, NOW + timedelta(minutes=2))
    [added] = [e for e in up.inbox if e["event_type"] == "POSITION_ADDED"]
    ladder = added["ladder_at_add"]
    view = tracker.positions(NOW + timedelta(minutes=2))["items"][0]
    assert ladder["basis"] == "FIRST_ENTRY_LADDER"
    assert ladder["quantity_before"] == 65 and ladder["quantity_after"] == 130
    assert ladder["add_price"] == 140.0 and ladder["average"] == view["avg_price"] == 130.0
    assert ladder["stop_at_entry"] == before["stop"] and ladder["stop_in_force"] == added["stop_in_force"]
    assert ladder["targets"] == before["targets"] and ladder["targets_hit"] == 0
    assert view["levels"]["stop"] == before["stop"] and view["levels"]["targets"] == before["targets"]   # not re-anchored
