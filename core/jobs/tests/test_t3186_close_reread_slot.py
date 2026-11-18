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


def test_the_morning_re_read_never_starts_a_batch_pass_of_its_own():
    """Owner brief 10 Nov 2026: a loop that has run all night starts no batch pass for the re-read (a no-work pass); its
    retries are its own, and a stale retry record of the batch state does not ride along with it."""
    state = LoopState(started_at=MORNING - timedelta(hours=8), batch_on_start_done=True)
    for minute in range(0, 3 * loop.CLOSE_REREAD_RETRY_MINUTES):
        acts = due_actions(MORNING + timedelta(minutes=minute), state)
        assert "batch" not in acts
    assert state.batch_cause is None


def test_never_the_same_evening_and_never_in_the_session():
    assert ACTION not in due_actions(datetime(2026, 11, 6, 16, 30, tzinfo=IST), LoopState())
    assert ACTION not in due_actions(datetime(2026, 11, 8, 18, 30, tzinfo=IST), LoopState())


def loop_no_login() -> int:
    from backtest.tools.day_close_reread import NO_LOGIN
    return NO_LOGIN


def test_t3190_the_watchlist_rebuild_is_retried_until_its_scan_is_saved_then_rests():
    from ideas.tomorrow_watchlist import MORNING_WAIT
    action, state = "watchlist_settled", LoopState()
    assert action not in due_actions(MORNING, state)   # P0 18 Nov 2026: not before the backtest re-read of 6 Nov is done
    close_reread_finished(state, 0)
    assert action in due_actions(MORNING, state)
    assert action not in due_actions(MORNING + timedelta(minutes=1), state)
    loop.watchlist_settled_finished(state, MORNING_WAIT)
    later = MORNING + timedelta(minutes=loop.CLOSE_REREAD_RETRY_MINUTES)
    assert action in due_actions(later, state)
    loop.watchlist_settled_finished(state, 0)
    assert action not in due_actions(later + timedelta(minutes=loop.CLOSE_REREAD_RETRY_MINUTES), state)
    assert action not in due_actions(datetime(2026, 11, 6, 16, 30, tzinfo=IST), LoopState())
