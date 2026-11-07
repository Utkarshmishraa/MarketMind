"""T-3034 (live 6 Nov 2026, M&M 3150 CE: bought at 62.00 at 09:15:14; the Tracker's read one second later saw 76.90 and
moved the rule stop from 40.70 to 60.90; a print at 60.85 eight seconds later raised TRAILING_STOP_HIT, and the premium
reached 158 within the hour). The price of the read that first finds a leg starts no trail; the rule runs from the
next read, a target reached on that read still moves the stop to its ladder rung (T-2844), and a leg already held keeps
its stop. Fixed clock, mocked ideas service, SIMULATED positions. The first two tests fail on the old code."""
from __future__ import annotations

from datetime import timedelta

from trades.tests.test_t2844_open_alerts import moves, trail_env  # noqa: F401  (fixture)
from trades.tests.test_t400_alerts import NOW, fill, poll, row


def stop_of(tracker) -> float:
    return tracker.positions(NOW, "all")["items"][0]["levels"]["current_stop"]


def found_at(tracker, up, ltp: float) -> None:
    """Entry 120, stop 96 (R 24), trail step 12: the leg's first read sees ``ltp``."""
    up.rows = [row(65, ltp)]
    up.fills = [fill("BUY", 120.0, NOW - timedelta(seconds=1), "b1")]
    poll(tracker, up, NOW)


def test_the_first_read_far_above_the_entry_moves_no_trail_and_a_dip_is_no_stop_hit(trail_env):  # noqa: F811
    tracker, up = trail_env
    found_at(tracker, up, 135.0)
    assert moves(tracker) == []                                    # old: [117.0] on the read that found the leg
    assert stop_of(tracker) == 96.0
    up.rows = [row(65, 116.0)]
    poll(tracker, up, NOW + timedelta(seconds=8))
    assert "TRAILING_STOP_HIT" not in up.types()              # old: a stop hit at 116 through the trail of 135
    assert "STOP_HIT" not in up.types()


def test_the_trail_runs_from_the_next_read(trail_env):  # noqa: F811
    tracker, up = trail_env
    found_at(tracker, up, 135.0)
    up.rows = [row(65, 136.0)]
    poll(tracker, up, NOW + timedelta(seconds=20))            # the gain is still there: the rule applies as always
    assert moves(tracker) == [118.0]


def test_a_real_stop_still_fires_on_the_first_read(trail_env):  # noqa: F811
    tracker, up = trail_env
    found_at(tracker, up, 95.0)
    assert "STOP_HIT" in up.types()


def test_a_target_reached_on_the_first_read_still_moves_the_ladder(trail_env):  # noqa: F811
    tracker, up = trail_env
    found_at(tracker, up, 151.0)
    assert "TARGET_1_HIT" in up.types()
    assert len(moves(tracker)) == 1                                # T-2844: the rung moves the stop on that read
    assert up.trail_calls[0]["targets_hit"] == 1 and up.trail_calls[0]["targets_answered"] == 0   # ladder, no trail


def test_a_leg_already_held_keeps_its_stop_and_its_trail(trail_env):  # noqa: F811
    tracker, up = trail_env
    found_at(tracker, up, 121.5)
    for minute, ltp in ((1, 135.0), (2, 130.0)):
        up.rows = [row(65, ltp)]
        poll(tracker, up, NOW + timedelta(minutes=minute))
    assert moves(tracker) == [117.0]                               # the second read's trail is the rule's, as before
    assert stop_of(tracker) == 117.0
