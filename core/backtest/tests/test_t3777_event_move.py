"""T-3777: the event move check (backtest.research.event_move). Hand-counted fixtures; no store, no clock. The old code had no
implied-against-realised event move at all."""
from __future__ import annotations

import pytest

from backtest.research import event_move as em


def test_the_implied_move_is_the_straddle_over_the_spot_and_the_realised_move_is_absolute():
    assert em.implied_move_pct(60.0, 1200.0) == pytest.approx(5.0)
    assert em.implied_move_pct(None, 1200.0) is None and em.implied_move_pct(60.0, 0) is None and em.implied_move_pct(-1, 10) is None
    assert em.realised_move_pct(100.0, 94.0) == pytest.approx(6.0) and em.realised_move_pct(100.0, 103.0) == pytest.approx(3.0)
    assert em.realised_move_pct(None, 1.0) is None and em.realised_move_pct(0, 1.0) is None


def test_without_dated_past_events_the_realised_side_is_unavailable_never_a_guess():
    got = em.check(5.0, [])
    assert got["state"] == "UNAVAILABLE" and "December 2026" in got["words"] and got["implied_pct"] == 5.0
    assert em.check(None, [3.0, 4.0, 5.0, 6.0])["state"] == "UNAVAILABLE"
    few = em.check(5.0, [3.0, 4.0, None])
    assert few["state"] == "TOO FEW" and few["past_events"] == 2 and "median_realised_pct" not in few


def test_with_enough_past_events_the_check_shows_the_typical_realised_move_beside_the_implied():
    got = em.check(5.0, [2.0, 4.0, 6.0, 8.0])
    assert got["state"] == "OK" and got["median_realised_pct"] == 5.0 and got["p75_realised_pct"] == 6.5
    assert got["words"] == "the options imply 5.0%; on its last 4 events of this kind it moved 5.0% (middle) and 6.5% (upper quarter)"
    assert em.LABEL.startswith("RESEARCH / UNCALIBRATED")


def test_the_record_counts_how_often_implied_was_larger_and_says_nothing_under_five_events():
    pairs = ([{"implied_pct": 5.0, "realised_pct": 3.0}] * 7 + [{"implied_pct": 4.0, "realised_pct": 6.0}] * 2
             + [{"implied_pct": 4.0, "realised_pct": 4.0}, {"implied_pct": None, "realised_pct": 1.0}])
    got = em.record(pairs)
    assert (got["events"], got["over_stated"], got["under_stated"]) == (10, 7, 2)       # the equal pair is neither; the unread one is out
    assert got["line"] == "implied over-stated the move 7 of 10 times"
    short = em.record(pairs[:3])
    assert short["line"] == "not enough events yet (3 of 5)" and "under_stated" not in short
