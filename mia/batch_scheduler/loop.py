"""Scheduler loop for the Docker stack (T-762, C-04): the container equivalent of the WSL systemd timers.

    python -m batch_scheduler.loop

Docker mode had no timers, so the after-close batches, the F&O ban list and the live-session recorder never ran.
This loop keeps the same schedule, on any host (the Windows laptop and the Linux cloud VM):

- batches: ``python -m batch_scheduler.cli run`` at the mia-batches.timer times (Mon-Fri IST) and once
  ``BATCH_START_DELAY_MINUTES`` after the loop starts (OnBootSec=5min). The runner itself decides what is due,
  catches up missed sessions and defers Kite-heavy jobs inside the live window; running it only at these times
  keeps failed jobs from being retried every few minutes. Deliberate difference from OnBootSec: on a trading day
  (Mon-Fri) a start before the first slot does NOT catch up at once, because a long catch-up (backtests take hours)
  would compete with the live session for CPU and Kite limits; the 16:00 slot runs it. Evening and weekend starts
  catch up after the delay as before;
- T-930 retries: a job that failed transiently records when it may run again (``next_attempt_at``, 15 min then
  60 min after the failure); the loop starts one batch pass when that time has passed, so the "will try again at"
  time on the Operations page is real. Not on a trading day between 08:15 IST and the first slot (16:00 runs it);
- ban list: ``market_events.cli download --source nse_fo_ban --scheduled-retry`` at the mia-ban-list.timer times
  (Mon-Fri IST); a slot missed while the container was down runs once on start (Persistent=true);
- recorder: ``replay_lab.tools.live_session_recorder --stop 15:35`` from 08:50 IST on Mon-Fri, restarted after a
  crash (mia-recorder.service Restart=on-failure), never started after its stop time.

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

IST = ZoneInfo("Asia/Kolkata")
# deploy/systemd/mia-batches.timer (Mon..Fri, Asia/Kolkata) + OnBootSec=5min
BATCH_SLOTS = tuple(time(h, m) for h, m in ((16, 0), (16, 20), (17, 5), (20, 0)))
BATCH_START_DELAY_MINUTES = int(os.getenv("BATCH_START_DELAY_MINUTES", "5"))
# deploy/systemd/mia-ban-list.timer (Mon..Fri, Asia/Kolkata)
BAN_SLOTS = tuple(time(h, m) for h, m in ((7, 30), (7, 50), (8, 5), (8, 20), (8, 40), (8, 55), (17, 30), (19, 0),
                                          (21, 30)))
RECORDER_START = time(8, 50)       # deploy/systemd/mia-recorder.timer
RECORDER_STOP = time(15, 35)       # mia-recorder.service --stop 15:35
RETRY_HOLD_START = time(8, 15)      # T-930: no retry pass from the change-freeze start until the first slot
RECORDER_MAX_STARTS = 5            # mia-recorder.service StartLimitBurst=5: a crashing recorder is not restarted all day
HEARTBEAT = Path(os.getenv("SCHEDULER_HEARTBEAT", "/tmp/scheduler-heartbeat"))
ORCHESTRATOR_URL = os.getenv("SCHEDULER_ORCHESTRATOR_URL", "http://orchestrator:8001")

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
    return day.weekday() < 5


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


def due_actions(now: datetime, state: LoopState, retry_at: datetime | None = None) -> list[str]:
    """Names of the actions to start at ``now`` (IST-aware), and record them in ``state``. ``retry_at`` is the
    earliest back-off retry recorded by the runner (T-930)."""
    now = now.astimezone(IST)
    today, clock = now.date(), now.time()
    actions: list[str] = []
    if state.started_at is None:
        state.started_at = now
        # Slots before the start are covered by the on-start run, as systemd's Persistent=true catch-up is.
        state.batch_slots_done.update((today, slot) for slot in BATCH_SLOTS if slot <= clock)
    batch_slots = [slot for slot in BATCH_SLOTS if _weekday(today) and slot <= clock
                   and (today, slot) not in state.batch_slots_done]
    started = state.started_at.astimezone(IST)
    waits_for_slot = _weekday(started.date()) and started.time() < BATCH_SLOTS[0]
    on_start = (not state.batch_on_start_done and not waits_for_slot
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
    _emit("scheduler_started", start_delay_minutes=BATCH_START_DELAY_MINUTES, orchestrator=ORCHESTRATOR_URL)
    while True:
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
        time_mod.sleep(30)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
