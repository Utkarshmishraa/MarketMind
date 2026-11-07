"""T-762 (C-04): the Docker jobs container's scheduler loop. T-1162: its schedule is config/batches.yaml `loop:` only
(the times of the retired systemd timers, unchanged). Pure schedule checks with a fixed IST clock; no process is started."""
from __future__ import annotations

import ast
import copy
from datetime import datetime, time, timedelta
from pathlib import Path

import pytest
import yaml

from jobs import loop
from jobs.jobs import CONFIG_PATH, ConfigError, load_loop_schedule, parse_config
from jobs.loop import BAN_SLOTS, IST, LoopState, due_actions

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
    # T-2063: the 16:00 pass is the one after-close chain; no 16:20 / 16:45 / 20:00 / night passes after it
    assert not [m for m in range(16 * 60 + 1, 24 * 60) if "batch" in due_actions(at(friday, m // 60, m % 60), state)]


def test_trading_day_start_inside_the_day_hold_waits_for_the_first_slot():
    """A long catch-up started in market hours would compete with the live session (backtests take hours).
    T-978: a start before 08:45 is not held any more (tests/test_t978_night_schedule.py): the night jobs catch up."""
    state = LoopState()
    for hour, minute in ((8, 45), (9, 30), (12, 30), (15, 30), (15, 59)):
        assert "batch" not in due_actions(at(THU, hour, minute), state)
    assert "batch" in due_actions(at(THU, 16, 0), state)


def hhmm(slots):
    return [slot.strftime("%H:%M") for slot in slots]


def test_batches_yaml_is_the_only_schedule_and_keeps_the_timer_times():
    raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    day = loop.SCHEDULE.on(THU.date())      # G8: anchors resolved in the day's era keep the regular-day times
    assert list(loop.SCHEDULE.batch_slots) == raw["loop"]["batch_slots_ist"]
    assert hhmm(day.batch_slots) == ["16:00"]                              # T-2063: the after-close chain
    assert hhmm(BAN_SLOTS) == raw["loop"]["ban_list_slots_ist"] == [
        "07:30", "07:50", "08:05", "08:20", "08:40", "08:55", "17:30", "19:00", "21:30"]
    # T-2063: no night passes any more: no job has a fixed time of its own
    assert not [j for j in raw["jobs"] if "at_ist" in j["schedule"]] and not hasattr(loop, "NIGHT_SLOTS")
    assert (day.day_hold_start, day.retry_hold_start) == (time(8, 45), time(8, 15))
    assert (day.recorder, loop.RECORDER_MAX_STARTS) == ((time(8, 50), time(15, 40)), 5)   # G8 #20: to the F&O close
    assert loop.BATCH_START_DELAY_MINUTES == 5
    command = loop.recorder_command(THU.date())
    assert command[command.index("--stop") + 1] == "15:40" and command[command.index("--date") + 1] == "2026-10-15"


def test_the_loop_has_no_clock_literals_of_its_own():
    tree = ast.parse(Path(loop.__file__).read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "time"
             and n.args and all(isinstance(a, ast.Constant) for a in n.args)]
    assert calls == [], "clock times belong in config/batches.yaml loop:"
    assert 'getenv("BATCH_START_DELAY_MINUTES"' not in Path(loop.__file__).read_text(encoding="utf-8")


def _raw():
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize("change", [
    lambda r: r["loop"].update(batch_slots_ist=["16:20", "16:00"]),          # not ascending
    lambda r: r["loop"].update(batch_slots_ist=[]),
    lambda r: r["loop"].update(ban_list_slots_ist=["25:00"]),
    lambda r: r["loop"].update(day_hold_start_ist="16:30"),                  # hold must end at the first batch slot
    lambda r: r["loop"].update(retry_hold_start_ist="09:00"),                # retry hold starts before the day hold
    lambda r: r["loop"].update(start_delay_minutes=-1),
    lambda r: r["loop"]["recorder"].update(start_ist="15:45"),               # start after stop
    lambda r: r["loop"].update(day_hold_start_ist="CM_CAS.opening"),         # not an anchor, not HH:MM
    lambda r: r["loop"]["recorder"].update(max_starts=0),
    lambda r: r["loop"].update(extra_slots=["10:00"]),                       # unknown key
    lambda r: r["loop"].pop("ban_list_slots_ist"),                           # missing key
])
def test_an_invalid_loop_schedule_refuses_startup(change, monkeypatch):
    # the order rules are checked on "today": pinned to a regular weekday (Muhurat Sun 8 Nov 2026 resolves its anchors
    # to other times, so the retry-hold rule did not trip on that day)
    import jobs.jobs as jobs_module
    monkeypatch.setattr(jobs_module, "datetime", type("FixedDatetime", (datetime,), {"now": classmethod(lambda cls, tz=None: THU)}))
    raw = copy.deepcopy(_raw())
    change(raw)
    with pytest.raises(ConfigError):
        parse_config(raw)


def test_a_config_without_a_loop_section_refuses_the_loop(tmp_path):
    raw = _raw()
    raw.pop("loop")
    path = tmp_path / "batches.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    assert parse_config(raw).loop is None               # the batch runner itself does not need it
    with pytest.raises(ConfigError):
        load_loop_schedule(path)


def test_a_late_start_runs_one_catch_up_batch_not_one_per_missed_slot():
    state = LoopState()
    actions = [due_actions(at(THU, 18, minute), state).count("batch") for minute in range(0, 30)]
    assert sum(actions) == 1                                               # the 16:00 chain missed -> one run
    assert "batch" in due_actions(at(THU + timedelta(days=1), 16, 0), state)   # then the next chain


def test_no_timer_batches_on_weekends():
    state = LoopState()
    due_actions(at(SAT, 9, 0), state)
    due_actions(at(SAT, 9, 10), state)                                     # the on-start run only
    assert "batch" not in due_actions(at(SAT, 16, 0), state)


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
    assert "recorder" in due_actions(at(THU, 15, 39), after)              # G8 #20: F&O trades to 15:40 (old 15:35)
    late = LoopState()
    assert "recorder" not in due_actions(at(THU, 15, 40), late)           # never started after its stop time


def test_recorder_targets_the_orchestrator_service_not_localhost():
    assert loop.recorder_command(THU.date())[-2:] == ["--url", loop.ORCHESTRATOR_URL]
    assert loop.ORCHESTRATOR_URL == "http://ideas:8001"
