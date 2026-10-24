"""Scheduler loop of the Docker jobs container (T-762, C-04; T-1162: the one scheduler).

    python -m batch_scheduler.loop

Every time it uses comes from the `loop:` section of config/batches.yaml (the only schedule, validated at start: an
invalid schedule refuses startup); the night passes are the night jobs' own at_ist times. On any host (the Windows
laptop and the Linux cloud VM):

- batches: ``python -m batch_scheduler.cli run`` at the batch slots (Mon-Fri IST), at the night slots (every day) and
  once ``start_delay_minutes`` after the loop starts. The runner itself decides what is due, catches up missed
  sessions, defers Kite-heavy jobs inside the live window and applies the T-978 night rules (night jobs never start in
  the 08:45-15:45 weekday hold or just before the open; a missed night waits for the next night window); running it
  only at these times keeps failed jobs from being retried every few minutes. On a weekday a start inside the day hold
  (day_hold_start_ist until the first batch slot) does NOT catch up at once, because a long catch-up would compete
  with the live session for CPU and Kite limits; the first slot runs it. T-978: a start before the hold (the laptop
  slept through the night) catches up after the delay, so the night jobs can still finish before the hold; evening and
  weekend starts catch up as before. A night slot that passed while the machine slept is run on waking, except inside
  the day hold (the runner would only defer the night jobs there);
- T-930 retries: a job that failed transiently records when it may run again (``next_attempt_at``, 15 min then
  60 min after the failure); the loop starts one batch pass when that time has passed, so the "will try again at"
  time on the Operations page is real. Not on a trading day between retry_hold_start_ist and the first slot;
- ban list: ``market_events.cli download --source nse_fo_ban --scheduled-retry`` at the ban-list slots (Mon-Fri IST);
  slots missed while the container was down run once on start;
- recorder: ``replay_lab.tools.live_session_recorder --stop <stop>`` inside its window on Mon-Fri, restarted after a
  crash at most ``max_starts`` times a day, never started after its stop time.

Every action is a child process, so a failing job cannot take the loop down. ``due_actions`` is pure (fixed clock in
tests). The loop writes a heartbeat file for the container health check. It never places, modifies or cancels orders.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time as time_mod
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import market_schedule
from batch_scheduler.jobs import load_loop_schedule

IST = ZoneInfo("Asia/Kolkata")
# T-1162: config/batches.yaml `loop:` is the only schedule (ConfigError here = the container refuses to start).
SCHEDULE = load_loop_schedule()
BATCH_SLOTS = SCHEDULE.batch_slots                # Mon-Fri
NIGHT_SLOTS = SCHEDULE.night_slots                # every day: the night jobs' at_ist (T-978)
DAY_HOLD_START = SCHEDULE.day_hold_start          # T-978: weekday hold until the first batch slot
BATCH_START_DELAY_MINUTES = SCHEDULE.start_delay_minutes
BAN_SLOTS = SCHEDULE.ban_slots                    # Mon-Fri
RECORDER_START = SCHEDULE.recorder_start
RECORDER_STOP = SCHEDULE.recorder_stop
RETRY_HOLD_START = SCHEDULE.retry_hold_start      # T-930
RECORDER_MAX_STARTS = SCHEDULE.recorder_max_starts
HEARTBEAT = Path(os.getenv("SCHEDULER_HEARTBEAT", "/tmp/scheduler-heartbeat"))
ORCHESTRATOR_URL = os.getenv("SCHEDULER_ORCHESTRATOR_URL", "http://decisions:8001")

BATCH = ("batch", [sys.executable, "-m", "batch_scheduler.cli", "run"])
BAN = ("ban_list", [sys.executable, "-m", "market_events.cli", "download", "--source", "nse_fo_ban",
                    "--scheduled-retry"])
RECORDER = ("recorder", [sys.executable, "-m", "replay_lab.tools.live_session_recorder", "--stop",
                         RECORDER_STOP.strftime("%H:%M"), "--url", ORCHESTRATOR_URL])


@dataclass
class LoopState:
    started_at: datetime | None = None
    batch_on_start_done: bool = False
    batch_slots_done: set[tuple[date, time]] = field(default_factory=set)
    ban_slots_done: set[tuple[date, time]] = field(default_factory=set)
    recorder_starts: dict[date, int] = field(default_factory=dict)
    recorder_running: bool = False
    retries_done: set[str] = field(default_factory=set)     # T-930: next_attempt_at values a pass was started for


def _weekday(day: date) -> bool:
    """Mon-Fri, or a served special session on an otherwise closed day (T-1613: Muhurat Sun 8 Nov 2026 gets the day
    hold, the after-close batch slots, the ban list and the recorder like a weekday session)."""
    return day.weekday() < 5 or market_schedule.load().special_session(day) is not None


def earliest_retry(state_file: Path) -> datetime | None:
    """T-930: the earliest ``next_attempt_at`` of a failed (job, session) round that is not stopped, read-only.
    Unreadable state = None (the timer slots still run)."""
    try:
        data = json.loads(Path(state_file).read_text(encoding="utf-8"))
        times = [datetime.fromisoformat(rec["next_attempt_at"])
                 for sessions in (data.get("jobs") or {}).values() for rec in (sessions or {}).values()
                 if isinstance(rec, dict) and rec.get("status") in ("FAILED", "TIMEOUT") and not rec.get("stopped")
                 and rec.get("next_attempt_at")]
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return None
    return min(times) if times else None


def day_held(now: datetime) -> bool:
    """T-978: weekday 08:45 until the first after-close slot: no on-start catch-up and no missed night slot."""
    local = now.astimezone(IST)
    return _weekday(local.date()) and DAY_HOLD_START <= local.time() < BATCH_SLOTS[0]


def due_actions(now: datetime, state: LoopState, retry_at: datetime | None = None) -> list[str]:
    """Names of the actions to start at ``now`` (IST-aware), and record them in ``state``. ``retry_at`` is the
    earliest back-off retry recorded by the runner (T-930)."""
    now = now.astimezone(IST)
    today, clock = now.date(), now.time()
    actions: list[str] = []
    if state.started_at is None:
        state.started_at = now
        # Slots before the start are covered by the on-start run.
        state.batch_slots_done.update((today, slot) for slot in BATCH_SLOTS + NIGHT_SLOTS if slot <= clock)
    batch_slots = [slot for slot in BATCH_SLOTS if _weekday(today) and slot <= clock
                   and (today, slot) not in state.batch_slots_done]
    night_slots = [slot for slot in NIGHT_SLOTS if slot <= clock and (today, slot) not in state.batch_slots_done]
    if night_slots and day_held(now):
        # T-978: slept through the night and woke inside the day hold: the runner would only defer the night jobs
        # (they wait for the next night window), so no pass is started in market hours for them.
        state.batch_slots_done.update((today, slot) for slot in night_slots)
        night_slots = []
    batch_slots += night_slots
    on_start = (not state.batch_on_start_done and not day_held(now)
                and (now - state.started_at).total_seconds() >= BATCH_START_DELAY_MINUTES * 60)
    held = _weekday(today) and RETRY_HOLD_START <= clock < BATCH_SLOTS[0]
    retry = (retry_at is not None and retry_at <= now and not held
             and retry_at.isoformat() not in state.retries_done)
    if retry:
        state.retries_done.add(retry_at.isoformat())
    if batch_slots or on_start or retry:
        actions.append("batch")
        state.batch_on_start_done = True
        state.batch_slots_done.update((today, slot) for slot in batch_slots)
    if _weekday(today):
        passed = [slot for slot in BAN_SLOTS if slot <= clock and (today, slot) not in state.ban_slots_done]
        if passed:                               # one run covers every slot missed so far today
            actions.append("ban_list")
            state.ban_slots_done.update((today, slot) for slot in passed)
        starts = state.recorder_starts.get(today, 0)
        if RECORDER_START <= clock < RECORDER_STOP and not state.recorder_running and starts < RECORDER_MAX_STARTS:
            actions.append("recorder")
            state.recorder_starts[today], state.recorder_running = starts + 1, True
    return actions


def main() -> int:  # pragma: no cover - process supervision; due_actions carries the schedule logic
    from market_observability.client import configure
    telemetry = configure("BATCH_SCHEDULER")
    _emit = telemetry.emit
    state = LoopState()
    commands = dict((BATCH, BAN, RECORDER))
    running: dict[str, subprocess.Popen] = {}
    try:
        from batch_scheduler.jobs import load_settings
        state_file = load_settings().state_file
    except Exception:  # noqa: BLE001 - bad config: the batch run itself reports it; slots still run
        state_file = None
    # T-1640: before any batch, the one-time copy of the files the batches used to write into other services' volumes
    # (never deletes a source, never overwrites a target). A failed copy refuses the start: an empty batch state would
    # re-run every missed session. The keeper holds the paper ledger's WAL files for its read-only readers.
    from batch_scheduler import store_move
    moved = store_move.run()
    _emit("jobs_store_move", state=moved["state"], level="ERROR" if moved["state"] == "failed" else "INFO",
          **{f"{name}_status": entry["status"] for name, entry in (moved.get("moves") or {}).items()})
    if moved["state"] == "failed":
        print(json.dumps(moved, indent=1), file=sys.stderr, flush=True)
        return 1
    keeper = store_move.WalKeeper([os.getenv("MIA_PAPER_LEDGER_DB", "").strip()])
    _emit("scheduler_started", start_delay_minutes=BATCH_START_DELAY_MINUTES, orchestrator=ORCHESTRATOR_URL)
    # T-1002: the shared supervisor's failure streak (orchestrator/supervisor.py) turns ticks that fail again and again
    # (for example a Popen that cannot start, an unwritable heartbeat) into ONE Operations incident, cleared by the
    # next good tick. A failed tick is logged with its error class and the loop goes on.
    import logging
    from orchestrator.supervisor import Supervisor
    supervisor = Supervisor(record=lambda event, data: _emit(event, **{"level": "ERROR", **data}))
    supervisor.announce()
    while True:
        try:
            keeper.refresh()
            tick(state, running, commands, state_file, _emit)
            supervisor.report("scheduler_loop")
        except Exception as error:  # noqa: BLE001 - logged + counted; one bad tick never ends the schedule
            logging.getLogger(__name__).warning("scheduler_tick_failed", exc_info=True,
                                                extra={"error_class": type(error).__name__})
            supervisor.report("scheduler_loop", error)
        time_mod.sleep(30)


def tick(state: LoopState, running: dict, commands: dict, state_file, _emit) -> None:  # pragma: no cover
    for name, proc in list(running.items()):
        code = proc.poll()
        if code is not None:
            _emit("scheduler_action_finished", action=name, exit=code)
            del running[name]
            if name == "recorder":
                state.recorder_running = False   # restarted next tick while inside its window
    retry_at = earliest_retry(state_file) if state_file else None
    for name in due_actions(datetime.now(IST), state, retry_at):
        if name in running:                  # a long batch is still going: the next tick catches up
            _emit("scheduler_action_skipped", action=name, reason="still_running")
            continue
        _emit("scheduler_action_started", action=name)
        running[name] = subprocess.Popen(commands[name])
    HEARTBEAT.write_text(datetime.now(IST).isoformat(timespec="seconds"))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
