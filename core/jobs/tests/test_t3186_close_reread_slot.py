"""T-3186: the loop starts the day-close re-read by itself after the morning login, retries it, and stops at the pre-open.
A pure ``due_actions`` on a fixed clock and the real session calendar (the Muhurat Sun 8 Nov 2026 is a session)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from jobs import loop
from jobs.loop import IST, LoopState, close_reread_finished, due_actions

MORNING = datetime(2026, 11, 8, 13, 10, tzinfo=IST)
ACTION = "day_close_reread"


def test_retried_until_it_finishes_then_not_again_for_that_session():
    state = LoopState()
    assert ACTION in due_actions(MORNING, state)
    assert ACTION not in due_actions(MORNING + timedelta(minutes=1), state)
    close_reread_finished(state, loop_no_login())                                 # no Kite login yet
    assert ACTION in due_actions(MORNING + timedelta(minutes=loop.CLOSE_REREAD_RETRY_MINUTES), state)
    close_reread_finished(state, 0)
    assert state.close_reread_done == date(2026, 11, 6)
    assert ACTION not in due_actions(MORNING + timedelta(minutes=2 * loop.CLOSE_REREAD_RETRY_MINUTES), state)


def test_never_the_same_evening_and_never_in_the_session():
    assert ACTION not in due_actions(datetime(2026, 11, 6, 16, 30, tzinfo=IST), LoopState())
    assert ACTION not in due_actions(datetime(2026, 11, 8, 18, 30, tzinfo=IST), LoopState())


def loop_no_login() -> int:
    from backtest.tools.day_close_reread import NO_LOGIN
    return NO_LOGIN
