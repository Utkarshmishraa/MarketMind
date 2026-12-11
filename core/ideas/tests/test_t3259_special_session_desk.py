"""T-3259 (Muhurat 8 Nov 2026 14:31: the Desk's index options read like a quiet day, "No setups today yet"): on a special
session the index rows of the Ideas page say so in plain words, from the session owner (shared.session) and the options
lane's own window: the session's name and the candle closes the lane alerts on, or why it cannot run (today's special
session times not confirmed from the circular; a session too short for the lane's window). A regular day is unchanged.
Fixed instants, the repo's verified schedule (Muhurat 8 Nov 2026: F&O 14:20-15:40, NSE/FAOP/76940) and an edited copy.
Fails on the old code: no special_note, no ``special`` watch input, and the index rows had one fixed line."""
from __future__ import annotations

from datetime import date, datetime

import shared.session as ms
from ideas import desk_view, desk_view_router
from ideas.tests.test_t1613_special_sessions import edited
from ideas.tests.test_t3266_desk_view import monitor_result
from shared.session import IST

MUHURAT = date(2026, 11, 8)


def _params(**over):
    from shared.contracts.ideas_params import load_params
    real = load_params()
    return {**real, "option_lane": {**real["option_lane"], **over}}


def test_on_the_muhurat_session_the_note_names_it_and_the_lanes_candle_window():
    now = datetime(2026, 11, 8, 14, 31, tzinfo=IST)
    note = desk_view_router.special_note(now, MUHURAT, ms.load(), _params(pick_candle_minutes=5, min_minutes_left=15))
    # the lane's window is the session's own: first 5-minute close after the 14:20 open, to 15 min before the 15:40 close
    assert note == ("Diwali Muhurat trading (a special session): the options lane runs, and an index option alert can "
                    "fire on a candle closing from 14:25 to 15:25.")


def test_a_session_too_short_for_the_window_says_no_index_alert_can_fire():
    now = datetime(2026, 11, 8, 14, 31, tzinfo=IST)
    note = desk_view_router.special_note(now, MUHURAT, ms.load(), _params(pick_candle_minutes=60, min_minutes_left=60))
    assert note.startswith("Diwali Muhurat trading (a special session): too short")


def test_a_special_session_whose_times_are_not_confirmed_says_the_lane_does_not_run(tmp_path):
    pending = edited(tmp_path, '    circulars: ["NSE/FAOP/76940", "NSE/CMTR/76941"]\n', '')
    assert pending.day_state(MUHURAT) == ms.SPECIAL_PENDING
    note = desk_view_router.special_note(datetime(2026, 11, 8, 11, 0, tzinfo=IST), date(2026, 11, 9), pending, _params())
    assert note == desk_view_router.SPECIAL_PENDING_NOTE


def test_a_regular_session_has_no_note():
    assert desk_view_router.special_note(datetime(2026, 11, 9, 10, 0, tzinfo=IST), date(2026, 11, 9), ms.load(),
                                         _params()) is None


def test_the_index_rows_on_the_ideas_page_carry_the_special_session_line():
    line = "Diwali Muhurat trading (a special session): the options lane runs, and an index option alert can fire."
    watch = {"levels": {"NIFTY": (25120.5, 24890.0)}, "live": {}, "special": line}
    rows = {r["key"]: r for r in desk_view.build(monitor_result(), {"version": "m1"}, None, watch)["rows"]}
    assert rows["level:NIFTY"]["why"] == f"{line} {desk_view.index_level_why('NIFTY')}"
    plain_day = {r["key"]: r for r in desk_view.build(monitor_result(), {"version": "m1"}, None,
                                                       {**watch, "special": None})["rows"]}
    assert plain_day["level:NIFTY"]["why"] == desk_view.index_level_why("NIFTY")
