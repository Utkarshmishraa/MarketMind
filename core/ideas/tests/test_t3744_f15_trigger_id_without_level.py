"""T-3744 / F-15 (fable review A 17 Nov 2026): a level row's trigger id no longer contains its level, so a changed level (the stored
day candle against the 1-minute bars, a rebuilt evening list) never alerts an alerted root and side again. Fixed instants, mocked
bars, SIMULATED prices; no network. Fails on the old code: the id hashed round(level, 2), so 100.05 was a new trigger."""
from __future__ import annotations

from datetime import date, timedelta

import shared.session
from ideas.ideas.option_lane import fire, watch
from ideas.tests.test_option_lane_fire import CFG, FRIDAY, _bars, _row


def _setup():
    opened = shared.session.session_open_at(FRIDAY)
    win = fire.window(FRIDAY, CFG)
    bars = _bars(opened, [99, 99, 99, 99, 101, 101, 101, 101, 101, 101, 101, 101, 101, 101, 101, 101])
    return win, bars, opened + timedelta(minutes=16, seconds=2)


def test_the_id_is_the_same_whatever_the_level_says():
    win, bars, at = _setup()
    first = fire.row_trigger(_row(level=100.00), bars, at, win, 5, FRIDAY)
    moved = fire.row_trigger(_row(level=100.05), bars, at, win, 5, FRIDAY)
    assert first is not None and moved is not None and first.trigger_id == moved.trigger_id   # old: two ids
    assert (first.level, moved.level) == (100.0, 100.05)                                       # the level stays a fact


def test_an_alerted_root_and_side_is_not_a_trigger_again_at_a_level_that_moved_by_ticks():
    win, bars, at = _setup()
    first = fire.row_trigger(_row(level=100.00), bars, at, win, 5, FRIDAY)
    decided = {first.trigger_id: "ALERTED"}
    assert fire.row_trigger(_row(level=100.05), bars, at, win, 5, FRIDAY, decided) is None      # old: returned a trigger
    assert fire.row_trigger(_row(level=100.00), bars, at, win, 5, FRIDAY, decided) is None


def test_another_root_side_family_or_session_is_another_trigger():
    win, bars, at = _setup()
    base = fire.row_trigger(_row(), bars, at, win, 5, FRIDAY).trigger_id
    other_root = watch.Row("TCS", 1, "CE", "INTRADAY_BREAKOUT", 100.0, "Not tested yet", watch.WATCHLIST)
    assert fire.row_trigger(other_root, bars, at, win, 5, FRIDAY).trigger_id != base
    assert fire._row_id(_row(), date(2026, 11, 9), None) != fire._row_id(_row(), FRIDAY, None)
