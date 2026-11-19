"""P0 data consistency (owner review brief 18 Nov 2026): the jobs loop runs the morning settled-close re-read before
anything that reads the backtest input stores. 18 Nov 2026 a deploy's rebuild started 07:43:54 (before the re-read was
due at 08:03) and replayed until 08:42:59 while the re-read rewrote the day stores for 17 Nov (done 08:09:15).

Pure ``due_actions`` / ``rebuild_hold`` on fixed clocks, the real session calendar, tmp data roots; the re-read's
COMPLETE record and the input lock are the real files. Each test fails on the old code (no dependency: the rebuild and
the watchlist started whenever their own rule said so)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest

import shared.session
from backtest.core import input_guard
from jobs import loop
from jobs.loop import IST, LoopState, due_actions


@pytest.fixture(autouse=True)
def _rebuild_on_deploy_switch_on(monkeypatch):
    """Owner 19 Nov 2026: batches.yaml ships loop.stale_rebuild.on_deploy false; these tests check the plan that applies
    with the switch ON (the other path: jobs/tests/test_owner_19nov_rebuild_switch.py)."""
    import dataclasses
    monkeypatch.setattr(loop, "SCHEDULE", dataclasses.replace(loop.SCHEDULE, rebuild_on_deploy=True))

WINDOW = datetime(2026, 11, 18, 8, 5, tzinfo=IST)       # the re-read of Tue 17 Nov is due (08:03 to the pre-open)
INCIDENT = datetime(2026, 11, 18, 7, 43, 54, tzinfo=IST)
IN_SESSION = datetime(2026, 11, 18, 10, 30, tzinfo=IST)
SESSION = date(2026, 11, 17)
REQUESTED = datetime(2026, 11, 17, 20, 0, tzinfo=IST)


@pytest.fixture(autouse=True)
def _todays_exception(monkeypatch):
    """The owner's dated exception for 18 Nov (deploy/ops.conf REBUILD_IN_SESSION_ON) stays on: the rebuild's own plan
    says start, so only the settled-close dependency can hold it."""
    monkeypatch.setenv(shared.session.REBUILD_IN_SESSION_ENV, "2026-11-18")


def _record(root, state: str, session: date = SESSION) -> None:
    path = root / input_guard.REREAD_PROGRESS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"session": session.isoformat(), "state": state}), encoding="utf-8")


def _tick(root, now, state, *, blocked=False):
    return due_actions(now, state, rebuild_requested_at=REQUESTED, reread_complete=loop.reread_record_check(root),
                       rebuild_held=loop.rebuild_hold(root, now), reread_blocked=blocked)


def test_the_re_read_goes_first_when_both_are_due(tmp_path):
    acts = _tick(tmp_path, WINDOW, LoopState())
    assert "day_close_reread" in acts and "stale_rebuild" not in acts
    # even with no hold reason given, a re-read due in the same tick goes first
    acts = due_actions(WINDOW, LoopState(), rebuild_requested_at=REQUESTED, test_day_waiting=True)
    assert "day_close_reread" in acts and "stale_rebuild" not in acts and "test_day" not in acts


def test_the_rebuild_cannot_start_while_the_re_read_runs_and_success_unlocks_it(tmp_path):
    state = LoopState()
    _tick(tmp_path, WINDOW, state)                                    # the re-read started
    writer = input_guard.take(tmp_path, exclusive=True, role=input_guard.WRITER)
    _record(tmp_path, "RUNNING")
    later = WINDOW + timedelta(minutes=2)
    assert "stale_rebuild" not in _tick(tmp_path, later, state)
    writer.close()
    _record(tmp_path, input_guard.REREAD_COMPLETE)
    loop.close_reread_finished(state, 0)
    acts = _tick(tmp_path, later + timedelta(minutes=1), state)
    assert acts.count("stale_rebuild") == 1 and "day_close_reread" not in acts


@pytest.mark.parametrize("state_word", ["RUNNING", "WINDOW_ENDED", "NO_LOGIN", "DOWN", "INTERRUPTED"])
def test_failed_interrupted_no_login_down_or_incomplete_never_unlock(tmp_path, state_word):
    _record(tmp_path, state_word)
    state = LoopState(close_reread_done=SESSION)    # even a loop that saw exit 0 (WINDOW_ENDED exits 0) is not enough
    assert "stale_rebuild" not in _tick(tmp_path, WINDOW, state)
    assert "watchlist_settled" not in _tick(tmp_path, WINDOW + timedelta(minutes=10), state)


def test_the_18_nov_start_before_the_re_read_is_held(tmp_path):
    held = loop.rebuild_hold(tmp_path, INCIDENT)
    assert held and "from 08:03" in held
    assert "stale_rebuild" not in _tick(tmp_path, INCIDENT, LoopState())


def test_a_window_that_ended_without_the_re_read_defers_until_the_after_close_chain(tmp_path):
    _record(tmp_path, "WINDOW_ENDED")
    held = loop.rebuild_hold(tmp_path, IN_SESSION)
    assert held and "before the pre-open" in held                     # never counted as done
    assert "stale_rebuild" not in _tick(tmp_path, IN_SESSION, LoopState())
    first = loop.SCHEDULE.on(IN_SESSION.date()).batch_slots[0]
    after = datetime.combine(IN_SESSION.date(), first, IST) + timedelta(minutes=1)
    assert loop.rebuild_hold(tmp_path, after) is None                 # the chain re-reads the session before its replay
    _record(tmp_path, input_guard.REREAD_COMPLETE)
    assert loop.rebuild_hold(tmp_path, IN_SESSION) is None


def test_a_restart_keeps_the_dependency_and_starts_no_second_rebuild(tmp_path):
    _record(tmp_path, "RUNNING")
    assert "stale_rebuild" not in _tick(tmp_path, IN_SESSION, LoopState())     # a fresh loop: the record on disk holds
    _record(tmp_path, input_guard.REREAD_COMPLETE)
    state = LoopState()
    assert _tick(tmp_path, IN_SESSION, state).count("stale_rebuild") == 1
    replay = input_guard.take(tmp_path, exclusive=False, role=input_guard.READER)   # that rebuild runs ...
    fresh = LoopState()                                                             # ... and the loop restarts
    held = loop.rebuild_hold(tmp_path, IN_SESSION + timedelta(minutes=30))
    assert held and "backtest replay" in held
    assert "stale_rebuild" not in _tick(tmp_path, IN_SESSION + timedelta(minutes=30), fresh)
    replay.close()


def test_the_re_read_waits_beside_a_reader_without_spending_its_retry(tmp_path):
    state = LoopState()
    assert "day_close_reread" not in _tick(tmp_path, WINDOW, state, blocked=True)
    assert state.close_reread_at is None
    assert "day_close_reread" in _tick(tmp_path, WINDOW + timedelta(seconds=30), state)


def test_the_settled_watchlist_waits_for_the_sessions_re_read(tmp_path):
    state = LoopState()
    assert "watchlist_settled" not in _tick(tmp_path, WINDOW, state)
    assert state.watchlist_settled_at is None                          # its retry is not spent while it waits
    _record(tmp_path, input_guard.REREAD_COMPLETE)
    assert "watchlist_settled" in _tick(tmp_path, WINDOW + timedelta(minutes=1), state)


def test_the_hold_is_said_once_per_reason():
    state = LoopState()
    assert loop.rebuild_hold_said(state, "x") == "backtest rebuild waits: x"
    assert loop.rebuild_hold_said(state, "x") is None
    assert loop.rebuild_hold_said(state, None) is None and state.rebuild_held_said is None
