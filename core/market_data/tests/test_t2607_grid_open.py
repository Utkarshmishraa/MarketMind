"""T-2607: market-data's intraday bar grid reads the session open from the one session owner (shared.session).

Old code: history_days.py hard-coded SESSION_OPEN = (9, 15), so every day, a special session included, was gridded
from 09:15 IST, and the session-literal guard only allowed it (test_t492_session_time_literals.py). Now the grid's
anchor is the cash market's continuous open of that date from config/session_schedule.yaml. No Kite, no network."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import shared.session
from market_data import history_days as hd

REGULAR = date(2026, 10, 23)
MUHURAT = date(2026, 11, 8)   # the Diwali Muhurat session (special_sessions in session_schedule.yaml)


def test_the_grid_is_the_schedules_open_not_a_literal():
    sched = shared.session.load()
    assert not hasattr(hd, "SESSION_OPEN")                                   # old code: (9, 15)
    for day in (REGULAR, MUHURAT):
        assert shared.session.grid_open(day) == sched.open_time(day, "CM_CAS", any_day=True)


def test_a_special_session_is_gridded_from_its_own_open():
    opened = shared.session.grid_open(MUHURAT)
    assert opened != shared.session.grid_open(REGULAR)                                   # old code: 09:15 on every day
    start = datetime.combine(MUHURAT, opened)
    assert hd.last_bar_open("10minute", start + timedelta(minutes=13)) == start + timedelta(minutes=10)
    assert hd.last_bar_open("10minute", start + timedelta(minutes=9)) == start
    assert hd.edges_are_clear("10minute", start - timedelta(minutes=30), start + timedelta(minutes=15))


def test_a_regular_day_keeps_its_grid():
    opened = shared.session.grid_open(REGULAR)
    start = datetime.combine(REGULAR, opened)
    for interval, minutes in (("5minute", 5), ("10minute", 10), ("30minute", 30), ("60minute", 60)):
        assert hd.last_bar_open(interval, start + timedelta(minutes=minutes + 1)) == start + timedelta(minutes=minutes)
