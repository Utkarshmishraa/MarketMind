"""T-2613: the backtest engine's "as of the open" cut-offs (contract catalogue snapshot, point-in-time universe) read
the day's open from the one session owner (shared.session.grid_open, shared with market-data's bar grid since
T-2607), never a literal of its own. Old code: engine.SESSION_OPEN = time(9, 15) on every day, a special session
included, and test_t492 allowed it. No Kite, no network."""
from __future__ import annotations

from datetime import date

import shared.session
from backtest.core import engine

REGULAR = date(2026, 10, 23)
MUHURAT = date(2026, 11, 8)   # the Diwali Muhurat session (special_sessions in session_schedule.yaml)


def test_the_engine_has_no_session_open_literal_and_reads_the_schedule():
    assert not hasattr(engine, "SESSION_OPEN")
    sched = shared.session.load()
    for day in (REGULAR, MUHURAT):
        assert shared.session.grid_open(day) == sched.open_time(day, "CM_CAS", any_day=True)
    assert shared.session.grid_open(MUHURAT) != shared.session.grid_open(REGULAR)   # old code: 09:15 on both


def test_a_date_no_era_covers_takes_the_nearest_eras_open():
    assert shared.session.grid_open(date(1990, 1, 2)) is not None
