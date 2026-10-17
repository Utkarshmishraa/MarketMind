"""T-762 (C-04): the Docker scheduler loop keeps the systemd timer schedule (mia-batches, mia-ban-list, mia-recorder).
Pure schedule checks with a fixed IST clock; no process is started."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from batch_scheduler import loop
from batch_scheduler.loop import BAN_SLOTS, IST, LoopState, due_actions

ROOT = Path(__file__).resolve().parents[2]
THU = datetime(2026, 10, 15, tzinfo=IST)       # a weekday
SAT = datetime(2026, 10, 17, tzinfo=IST)


def at(day: datetime, hh: int, mm: int) -> datetime:
    return day.replace(hour=hh, minute=mm)


def test_evening_start_catches_up_after_the_delay_then_only_at_timer_slots():
    state = LoopState()
    assert "batch" not in due_actions(at(THU, 20, 30), state)
    assert "batch" in due_actions(at(THU, 20, 30 + loop.BATCH_START_DELAY_MINUTES), state)
    for minute in range(31 + loop.BATCH_START_DELAY_MINUTES, 60):         # no retry storm between slots
        assert "batch" not in due_actions(at(THU, 20, minute), state)
    friday = THU + timedelta(days=1)
    assert "batch" in due_actions(at(friday, 16, 0), state)
    assert "batch" not in due_actions(at(friday, 16, 1), state)
    assert "batch" in due_actions(at(friday, 16, 20), state)


def test_trading_day_start_inside_the_day_hold_waits_for_the_first_slot():
    """A long catch-up started in market hours would compete with the live session (backtests take hours).
    T-978: a start before 08:45 is not held any more (tests/test_t978_night_schedule.py): the night jobs catch up."""
    state = LoopState()
    for hour, minute in ((8, 45), (9, 30), (12, 30), (15, 30), (15, 59)):
        assert "batch" not in due_actions(at(THU, hour, minute), state)
    assert "batch" in due_actions(at(THU, 16, 0), state)


def test_batch_slots_match_the_systemd_timer():
    timer = (ROOT / "deploy" / "systemd" / "mia-batches.timer").read_text(encoding="utf-8")
    expected = [line.split()[1] for line in timer.splitlines() if line.startswith("OnCalendar=Mon..Fri")]
    assert [slot.strftime("%H:%M") for slot in loop.BATCH_SLOTS] == expected
    night = [line.split()[1] for line in timer.splitlines() if line.startswith("OnCalendar=*-*-*")]
    assert [slot.strftime("%H:%M") for slot in loop.NIGHT_SLOTS] == night      # T-978


def test_a_late_start_runs_one_catch_up_batch_not_one_per_missed_slot():
    state = LoopState()
    actions = [due_actions(at(THU, 18, minute), state).count("batch") for minute in range(0, 30)]
    assert sum(actions) == 1                                               # 16:00, 16:20, 17:05 missed -> one run
    assert "batch" in due_actions(at(THU, 20, 0), state)


def test_no_timer_batches_on_weekends():
    state = LoopState()
    due_actions(at(SAT, 9, 0), state)
    due_actions(at(SAT, 9, 10), state)                                     # the on-start run only
    assert "batch" not in due_actions(at(SAT, 16, 0), state)


def test_ban_list_slots_match_the_systemd_timer():
    timer = (ROOT / "deploy" / "systemd" / "mia-ban-list.timer").read_text(encoding="utf-8")
    expected = [line.split()[1] for line in timer.splitlines() if line.startswith("OnCalendar=Mon..Fri")]
    assert [slot.strftime("%H:%M") for slot in BAN_SLOTS] == expected


def test_ban_list_runs_once_per_slot_and_catches_up_missed_slots_once():
    state = LoopState()
    assert "ban_list" not in due_actions(at(THU, 7, 29), state)
    assert "ban_list" in due_actions(at(THU, 7, 30), state)
    assert "ban_list" not in due_actions(at(THU, 7, 31), state)
    late = LoopState()                                  # container started at 08:30: one catch-up run, not three
    assert due_actions(at(THU, 8, 30), late).count("ban_list") == 1
    assert "ban_list" not in due_actions(at(THU, 8, 31), late)
    assert "ban_list" in due_actions(at(THU, 8, 40), late)


def test_no_ban_list_or_recorder_on_weekends():
    state = LoopState()
    actions = due_actions(at(SAT, 9, 0), state) + due_actions(at(SAT, 9, 10), state)
    assert "ban_list" not in actions and "recorder" not in actions


def test_recorder_runs_inside_its_window_and_restarts_only_a_few_times():
    state = LoopState()
    assert "recorder" not in due_actions(at(THU, 8, 49), state)
    assert "recorder" in due_actions(at(THU, 8, 50), state)
    assert "recorder" not in due_actions(at(THU, 8, 51), state)            # already running
    for minute in range(52, 52 + loop.RECORDER_MAX_STARTS + 3):            # it keeps crashing
        state.recorder_running = False
        due_actions(at(THU, 9, minute), state)
    assert state.recorder_starts[THU.date()] == loop.RECORDER_MAX_STARTS
    after = LoopState()
    assert "recorder" not in due_actions(at(THU, 15, 35), after)          # never started after its stop time


def test_recorder_targets_the_orchestrator_service_not_localhost():
    assert loop.RECORDER[1][-2:] == ["--url", loop.ORCHESTRATOR_URL]
    assert loop.ORCHESTRATOR_URL == "http://orchestrator:8001"
