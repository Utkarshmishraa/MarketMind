"""Scheduler loop of the Docker jobs container (T-762, C-04; T-1162: the one scheduler).

    python -m jobs.loop

Every time it uses comes from the `loop:` section of config/batches.yaml (the only schedule, validated at start: an
invalid schedule refuses startup). On any host (the Windows laptop and the Linux cloud VM):

- batches: ``python -m jobs.cli run`` at the batch slots (session days) and once ``start_delay_minutes``
  after the loop starts. T-2063 (owner 26 Oct): the first slot starts the ONE after-close chain (the evening jobs, then
  the heavy night-hold jobs straight after them, in one pass; the runner decides what is due, catches up missed
  sessions, defers Kite-heavy jobs inside the live window and keeps night-hold jobs out of the market-day hold);
  running it only at these times keeps failed jobs from being retried every few minutes. On a session day a start
  inside the day hold (day_hold_start_ist until the first batch slot) does NOT catch up at once, because a long
  catch-up would compete with the live session for CPU and Kite limits; the first slot runs it. A start before the hold
  (the machine was off after the close) catches up after the delay;
- T-930 retries: a job that failed transiently records when it may run again (``next_attempt_at``, 15 min then
  60 min after the failure); the loop starts one batch pass when that time has passed, so the "will try again at"
  time on the Operations page is real. Not on a session day between retry_hold_start_ist and the first slot. Owner
  brief 10 Nov 2026: only for a record the runner would run (jobs.eligibility, the runner's own planner), once per
  (job, session, retry time), remembered across restarts in ``loop-memory.json`` beside the batch state;
- G8 (audit item 4) / T-3568: a job waiting for a Kite login (LOGIN_NEEDED, inside its window) runs again as soon as
  market-data says the Kite session is verified (jobs.retry_policy.login_verified, read only while a job waits), not
  only at the next fixed slot; never while a batch pass still runs (that wake is kept, not spent), at most once every
  LOGIN_WAKE_MINUTES. Before (14 Nov 2026): the login file's change woke one pass, spent while the start-up pass was
  still running, and before market-data had verified the token;
- ban list: ``market_events.cli download --source nse_fo_ban --scheduled-retry`` at the ban-list slots (session days);
  slots missed while the container was down run once on start;
- combined OI (T-2284): ``market_events.combined_oi --previous-session`` at the morning combined-OI slots (session
  days, schedule anchors before the day hold): NSE Clearing's MWPL file of the previous session; missed slots run
  once on start, a stored file is skipped;
- recorder: ``backtest.tools.live_session_recorder --stop <stop>`` inside its window on verified trading days only
  (G8 #20: never on a holiday or an UNKNOWN day), the window from the day's era (start CM_CAS.open-25m, stop the F&O
  close), restarted after a crash at most ``max_starts`` times a day, never started after its stop time;
- T-2162 recorder watch: inside that window on a verified trading day, a session log with no write for
  ``RECORDER_SILENT_AFTER_SECONDS`` (dead, hung, or out of restarts) fails the supervised pass ``session_recorder``; the
  shared supervisor turns the streak into ONE Operations incident (``worker_failing``) and clears it at the next write
  or at the window's end. Off-market, on a holiday or an UNKNOWN day it says nothing;
- T-2764 GIFT NIFTY: ``python -m jobs.gift_nifty --slot <name>`` (one market-data read: a read-only Kite /quote) at the
  fixed ``loop.gift_nifty`` reads on verified trading days only (basis before the close, night, morning with retries
  while Kite is not logged in, pre-open) and once at start-up before the open (``gift_due``);
- T-1392 Test a day: ``backtest.sandbox.day_runs work`` while a run request waits in the decisions-owned spool (read
  only here), outside the change freeze (shared.session.change_freeze), one run at a time;
- T-3103 Test a setup: ``backtest.setup_runs work`` the same way: a waiting request, outside the change freeze, never beside
  a Test-a-day run (a Test-a-day request goes first);
- T-3413 a deploy's backtest rebuild: the deploy only queues it (``backtest.core.stale_check --request``); while that
  request waits, outside the change freeze, with no batch pass and no Test-a-day / Test-a-setup run going, the loop runs
  ``jobs.cli run --job backtest_stale_rebuild --force-session <its newest due session>`` (the jobs runner: one jobs
  lock, the batch state, its timeout; the rebuild resumes from its run checkpoint). The request is removed when that
  run ends, unless the jobs lock was busy (tried again after REBUILD_RETRY_MINUTES) or a newer request came meanwhile;
  a batch pass refused on the lock while it ran is started again once it ends. Owner 17 Nov 2026 (three deploys on 16-17
  Nov started three hour-long rebuilds that paused every agent's tests): never right after a deploy (``rebuild_plan``,
  ``loop.stale_rebuild``): when no new deploy came for ``quiet_minutes`` and it is before the morning cut-off, on
  ``quiet_workers`` workers (env MIA_BACKTEST_WORKERS through the jobs runner); at the cut-off of a session day a request
  still waiting starts with the normal pool; one made after the cut-off on a session day waits for the after-close
  chain (whose backtest_stale_rebuild clears it). The jobs log says in plain words when it will start;
- T-3186 the day-close re-read: ``backtest.tools.day_close_reread`` inside ``shared.session.day_close_reread_due``, retried
  until it finishes for the session (it waits for the owner's Kite login; ideas does the same for its store by itself);
- T-3190 the watchlist on the settled closes: ``ideas.tomorrow_watchlist morning`` inside the same window, retried until ideas'
  settled scan is saved and the list for the coming session is rebuilt from it.
- P0 data consistency (owner review brief 18 Nov 2026; 18 Nov a deploy's rebuild replayed 07:43-08:42 while the re-read
  rewrote its day stores 08:03-08:09): the re-read goes first. A deploy's rebuild waits while the session's re-read is
  due and not COMPLETE, from ``input_guard.REREAD_LEAD_MINUTES`` before it is due, and (window ended without it) until the
  after-close chain; COMPLETE is the re-read's own record on disk (backtest.core.input_guard.reread_complete), so a
  restart keeps the wait; a replay or the re-read holding the input lock also holds it (no second rebuild after a
  restart). The watchlist on the settled closes starts only once that re-read is COMPLETE. The re-read never starts
  beside a Test-a-day, a Test-a-setup or the rebuild, and those never start beside it (one input writer or readers).
- owner 11 Nov 2026 the provisional watchlist: ``ideas.tomorrow_watchlist provisional`` inside ``loop.provisional_watchlist``
  (build 5 minutes before the F&O stocks' continuous close CM_CAS, ready by that close) on verified trading days, retried until
  built or the window ends.

Day rules (G8 #20, shared.session only, no weekday arithmetic): "session day" = ``may_be_session`` (a trading day, a
served special session such as Muhurat, or an UNKNOWN weekday: the holds stay on when the calendar cannot answer); a
verified weekday holiday is not one, so its catch-up is not held all day.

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
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable

import shared.session
from jobs.jobs import load_loop_schedule
from jobs.retry_policy import login_verified

from shared.session import IST   # T-2838: the one IST constant
# T-1162: config/batches.yaml `loop:` is the only schedule (ConfigError here = the container refuses to start).
SCHEDULE = load_loop_schedule()
BATCH_START_DELAY_MINUTES = SCHEDULE.start_delay_minutes
BAN_SLOTS = SCHEDULE.ban_slots                    # session days
RECORDER_MAX_STARTS = SCHEDULE.recorder_max_starts
HEARTBEAT = Path(os.getenv("SCHEDULER_HEARTBEAT", "/tmp/scheduler-heartbeat"))
ORCHESTRATOR_URL = os.getenv("SCHEDULER_ORCHESTRATOR_URL", "http://ideas:8001")
# T-3568: a verified login wakes at most one pass this often while a job still waits for it (a job that fails on the
# login again although market-data says it is verified). A technical bound, no trading value.
LOGIN_WAKE_MINUTES = 15

BATCH = ("batch", [sys.executable, "-m", "jobs.cli", "run"])
BAN = ("ban_list", [sys.executable, "-m", "market_events.cli", "download", "--source", "nse_fo_ban",
                    "--scheduled-retry"])
AIAD_INTAKE = ("aiad_intake", [sys.executable, "-m", "jobs.ai_intake"])
# T-2284: NSE Clearing's combined OI (MWPL) file of the previous session, at the morning slots (skips once stored)
COMBINED_OI = ("combined_oi", [sys.executable, "-m", "market_events.combined_oi", "--previous-session"])
TEST_DAY = ("test_day", [sys.executable, "-m", "backtest.sandbox.day_runs", "work"])
SETUP_TEST = ("setup_test", [sys.executable, "-m", "backtest.setup_runs", "work"])
# T-2764: one GIFT NIFTY read (market-data's read-only /quote) at a loop.gift_nifty slot (gift_command adds --slot)
GIFT_NIFTY = ("gift_nifty", [sys.executable, "-m", "jobs.gift_nifty"])
# T-3186: Kite's corrected day closes into the backtest and replay day stores, after the morning login, before the pre-open
CLOSE_REREAD = ("day_close_reread", [sys.executable, "-m", "backtest.tools.day_close_reread"])
# T-3190: the coming session's watchlist rebuilt from the corrected closes, once ideas' settled scan is saved
WATCHLIST_SETTLED = ("watchlist_settled", [sys.executable, "-m", "ideas.tomorrow_watchlist", "morning"])
# Owner 11 Nov 2026: the provisional next-session list in session (loop.provisional_watchlist: the close minus N minutes)
WATCHLIST_PROVISIONAL = ("watchlist_provisional", [sys.executable, "-m", "ideas.tomorrow_watchlist", "provisional"])
CLOSE_REREAD_RETRY_MINUTES = 5   # no login yet (or market-data starting): asked again; a technical wait, no trading value
# T-3413: a deploy's queued backtest rebuild, run as the after-close job of the same name through the jobs runner
REBUILD_JOB = "backtest_stale_rebuild"
STALE_REBUILD = ("stale_rebuild", [sys.executable, "-m", "jobs.cli", "run", "--job", REBUILD_JOB])
REBUILD_RETRY_MINUTES = 5        # the jobs lock was busy (a pass started by hand): asked again; a technical wait
EXIT_BUSY = 75                   # jobs.cli: another jobs run holds the lock


# T-2162: the recorder appends a HEARTBEAT every poll (T-1103; its default --interval is 60 s, recorder_command passes
# none). 3 missed polls = silent. UNCALIBRATED (an ARCHITECT choice: alert latency against a slow poll).
RECORDER_SILENT_AFTER_SECONDS = 180
RECORDER_WORKER = "session_recorder"


class RecorderSilent(RuntimeError):
    """The session recorder stopped writing in session (T-2162)."""


def recorder_last_write(day: date) -> datetime | None:
    """When the recorder last wrote ``day``'s session log (file modification time), or None without one."""
    from backtest.tools.live_session_recorder import log_file
    try:
        return datetime.fromtimestamp(log_file(day).stat().st_mtime, IST)
    except OSError:
        return None


def recorder_silence(now: datetime, last_write: datetime | None) -> RecorderSilent | None:
    """T-2162: a RecorderSilent when, inside the recorder window of a verified trading day (shared.session via the
    loop schedule), the session log has not been written for RECORDER_SILENT_AFTER_SECONDS; None otherwise (off-market,
    holiday, UNKNOWN day, the first minutes of the window, or a fresh write). Pure: fixed clock in tests."""
    now = now.astimezone(IST)
    today = now.date()
    window = SCHEDULE.on(today).recorder
    if window is None or not recording_day(today) or not window[0] <= now.time() < window[1]:
        return None
    limit = RECORDER_SILENT_AFTER_SECONDS
    if (now - datetime.combine(today, window[0], IST)).total_seconds() < limit:
        return None                               # just started: its first poll is still coming
    if last_write is not None and (now - last_write.astimezone(IST)).total_seconds() <= limit:
        return None
    seen = f"last write {last_write.astimezone(IST):%H:%M} IST" if last_write else "nothing written today"
    return RecorderSilent(f"the live-session recorder has written nothing for over {limit // 60} min in session "
                          f"({seen}); the session log has a gap until it writes again")


def recorder_command(day: date) -> list[str] | None:
    """The recorder for ``day``, stopping at that day's resolved stop (the F&O close of its era); None without one."""
    window = SCHEDULE.on(day).recorder
    if window is None:
        return None
    return [sys.executable, "-m", "backtest.tools.live_session_recorder", "--date", day.isoformat(),
            "--stop", window[1].strftime("%H:%M"), "--url", ORCHESTRATOR_URL]


@dataclass
class LoopState:
    started_at: datetime | None = None
    batch_on_start_done: bool = False
    batch_slots_done: set[tuple[date, time]] = field(default_factory=set)
    ban_slots_done: set[tuple[date, time]] = field(default_factory=set)
    combined_oi_slots_done: set[tuple[date, time]] = field(default_factory=set)   # T-2284
    recorder_starts: dict[date, int] = field(default_factory=dict)
    recorder_running: bool = False
    # T-930: the retries a pass was started for, RetryWake.key (job|session|next_attempt_at) -> when (ISO). Owner brief
    # 10 Nov (P0): kept in LOOP_MEMORY across restarts, so a restart never starts a second pass for the same retry, and a
    # record whose retry time changed is a new key (it runs again).
    retries_done: dict[str, str] = field(default_factory=dict)
    login_wake_at: datetime | None = None                   # T-3568: the last pass started for a verified login
    batch_cause: str | None = None                          # P1: why due_actions started the last batch pass
    aiad_intake_at: datetime | None = None                  # T-1206: the last intake request started
    aiad_off: bool = False                                  # T-1206: the last intake found AI off (logged once)
    # T-2764: GIFT NIFTY reads: slots started, the day a morning read succeeded, the start-up read (None = not decided
    # yet, True = still to do), its last try, and the read running now (slot, started)
    gift_slots_done: set[tuple[date, time]] = field(default_factory=set)
    gift_morning_done: date | None = None
    gift_startup: bool | None = None
    gift_startup_at: datetime | None = None
    gift_running: tuple[str, datetime] | None = None
    # T-3186: the session whose day closes were read again, the session being read, and the last try
    close_reread_done: date | None = None
    close_reread_session: date | None = None
    close_reread_at: datetime | None = None
    watchlist_settled_done: date | None = None
    watchlist_settled_session: date | None = None
    watchlist_settled_at: datetime | None = None
    # owner 11 Nov 2026: the day the provisional list was built (exit 0) and its last try
    provisional_done: date | None = None
    provisional_at: datetime | None = None
    # T-3413: the queued rebuild request being run (its requested_at), the last start, and a batch pass refused on the
    # jobs lock while it ran (started again once it ends)
    rebuild_claim: str | None = None
    rebuild_at: datetime | None = None
    rebuild_workers: int | None = None      # owner 17 Nov 2026: the quiet run's small pool (None = the normal pool)
    rebuild_said: str | None = None         # the waiting line last logged (once per request and plan)
    rebuild_held_said: str | None = None    # P0: the settled-close wait line last logged (once per reason)
    batch_after_rebuild: bool = False


def session_day(day: date) -> bool:
    """The loop's holds, batch slots and ban list (G8 #20): ``may_be_session`` - a trading day, a served special session
    (T-1613: Muhurat Sun 8 Nov 2026) or an UNKNOWN weekday (holds stay on). A verified holiday or weekend: False."""
    return shared.session.load().may_be_session(day)


def recording_day(day: date) -> bool:
    """The recorder (G8 #20): only a verified trading day (a holiday or UNKNOWN day records no fake session log)."""
    return shared.session.load().is_trading_day(day) is True


def read_batch_state(state_file: Path) -> dict | None:
    """The runner's state file, read-only; None when missing or unreadable (the slots still run)."""
    try:
        data = json.loads(Path(state_file).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("jobs"), dict) else None


def login_waiting(state_file: Path, now: datetime, planner) -> bool:
    """G8 item 4: True while a (job, session) record the runner would run failed on a dead Kite login and its window
    is still open (``retry_until`` in the future), read-only (jobs.eligibility, the runner's own rule). Unreadable
    state = False (the slots still run)."""
    data = read_batch_state(state_file)
    if data is None or planner is None:
        return False
    try:
        return bool(planner.login_waiting(now, data))
    except (ValueError, TypeError, AttributeError, KeyError):
        return False


def earliest_retry(state_file: Path, planner, now: datetime):
    """T-930 / owner brief 10 Nov (P0): the earliest back-off retry (jobs.eligibility.RetryWake) of a record the runner
    would run at that time: the latest due session of a ``catch_up: latest`` job (an older failed session of such a job
    never wakes the loop), any due session of an ``each`` job, never a stopped round or an ended login window.
    Read-only. Unreadable state or no planner = None (the timer slots still run)."""
    data = read_batch_state(state_file)
    if data is None or planner is None:
        return None
    try:
        return planner.retry_wake(now, data)
    except (ValueError, TypeError, AttributeError, KeyError):
        return None


# Owner brief 10 Nov (P0): the loop's retry dedup survives a container restart. One small JSON file beside the batch
# state (atomic: temp file + rename); a missing or malformed file is an empty memory (one WARNING event), never a crash.
# Only this is kept; slots, recorder starts and the rest start fresh by design (T-3568: a verified login is read again
# after a restart, so a job still waiting for it wakes one pass then).
LOOP_MEMORY = "loop-memory.json"
MEMORY_KEEP_DAYS = 14        # a handled retry older than this is forgotten (its record moved on long ago)


def memory_path(state_file: Path) -> Path:
    return Path(state_file).with_name(LOOP_MEMORY)


def load_memory(path: Path, state: LoopState) -> str | None:
    """Fill ``state`` from the memory file. Returns None when loaded (or no file yet), else why it was ignored."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        return f"unreadable: {type(exc).__name__}"
    try:
        data = json.loads(raw)
        retries = data.get("retries_done") if isinstance(data, dict) else None
        if not isinstance(retries, dict):
            raise ValueError("retries_done is not a mapping")
    except (ValueError, AttributeError) as exc:
        return f"malformed: {exc}"[:200]
    state.retries_done = {str(k): str(v) for k, v in retries.items() if isinstance(k, str)}
    return None


def save_memory(path: Path, state: LoopState, now: datetime) -> None:
    """Write the memory atomically, dropping handled retries older than MEMORY_KEEP_DAYS."""
    cutoff = now - timedelta(days=MEMORY_KEEP_DAYS)

    def fresh(at: str) -> bool:
        try:
            return datetime.fromisoformat(at) >= cutoff
        except ValueError:
            return False
    state.retries_done = {k: v for k, v in state.retries_done.items() if fresh(v)}
    body = {"version": 1, "retries_done": state.retries_done}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(body, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


GIFT_STARTUP = "startup"
GIFT_MORNING = ("morning", "morning_retry", GIFT_STARTUP)
GIFT_STUCK_MINUTES = 10     # a read that never reported back (its process could not start) frees the slot after this


def gift_due(now: datetime, state: "LoopState") -> str | None:
    """T-2764 (owner 5 Nov 2026): the GIFT NIFTY read to start now, or None. On a VERIFIED trading day only (a holiday,
    weekend or UNKNOWN day: no read): each loop.gift_nifty slot once, inside its grace after its time (basis ~15:25,
    night ~21:30, morning ~08:30, pre-open ~09:05); a morning_retry slot (08:45, 09:00) only while no morning read has
    succeeded (Kite not logged in at 08:30). Start-up read: when the loop starts on a trading day before the open, one
    read (market-data skips it when a read for the coming open exists), tried again every startup_retry_minutes while
    it fails (Kite not logged in, market-data still starting) until the open. Records the choice in ``state``."""
    local = now.astimezone(IST)
    today = local.date()
    if state.gift_running is not None:
        if (local - state.gift_running[1]).total_seconds() < GIFT_STUCK_MINUTES * 60:
            return None
        state.gift_running = None
    if not recording_day(today) or not SCHEDULE.gift_slots:
        state.gift_startup = False
        return None
    opens = shared.session.session_open_at(today, "CM_CAS")
    grace = timedelta(minutes=SCHEDULE.gift_grace_minutes)
    if state.gift_startup is None:           # the loop's first look: a start-up read is due before the open
        state.gift_startup = opens is not None and local < opens
    due = None
    for name, slot in SCHEDULE.gift_on(today):
        at = datetime.combine(today, slot, IST)
        if at <= local < at + grace and (today, slot) not in state.gift_slots_done:
            state.gift_slots_done.add((today, slot))
            if not (name == "morning_retry" and state.gift_morning_done == today):
                due = name
    if due is None and state.gift_startup:
        if opens is None or local >= opens:
            state.gift_startup = False
        elif state.gift_startup_at is None or \
                (local - state.gift_startup_at).total_seconds() >= SCHEDULE.gift_startup_retry_minutes * 60:
            state.gift_startup_at, due = local, GIFT_STARTUP
    if due is not None:
        state.gift_running = (due, local)
    return due


def gift_finished(state: "LoopState", code: int, now: datetime) -> None:
    """T-2764: a GIFT read ended. Exit 0 (recorded, refused, or nothing to read) ends the morning retries when it was a
    morning read at or after the morning slot, and ends the start-up read; any other exit (Kite not logged in,
    market-data down, a failure) leaves them armed."""
    slot = state.gift_running[0] if state.gift_running else None
    state.gift_running = None
    if code != 0 or slot not in GIFT_MORNING:
        return
    local = now.astimezone(IST)
    state.gift_startup = False                # a morning read worked: the start-up read is not needed any more
    morning = next((t for n, t in SCHEDULE.gift_on(local.date()) if n == "morning"), None)
    if morning is not None and local.time() >= morning:
        state.gift_morning_done = local.date()


def gift_command(slot: str) -> list[str]:
    return [*GIFT_NIFTY[1], "--slot", slot]


def day_held(now: datetime) -> bool:
    """T-978: on a session day from the day-hold start (CM_CAS.open-30m: 08:45, Muhurat 13:50) until the first
    after-close slot: no on-start catch-up and no missed night slot."""
    local = now.astimezone(IST)
    times = SCHEDULE.on(local.date())
    return (session_day(local.date()) and bool(times.batch_slots)
            and times.day_hold_start <= local.time() < times.batch_slots[0])


def due_actions(now: datetime, state: LoopState, retry=None,
                login_ready: bool = False, test_day_waiting: bool = False,
                setup_test_waiting: bool = False, batch_running: bool = False,
                rebuild_requested_at: datetime | None = None, rebuild_running: bool = False,
                reread_complete: Callable[[date], bool] | None = None, rebuild_held: str | None = None,
                reread_blocked: bool = False) -> list[str]:
    """Names of the actions to start at ``now`` (IST-aware), and record them in ``state``. ``retry`` is the earliest
    back-off retry the runner would run (jobs.eligibility.RetryWake, from ``earliest_retry``): one pass when its time
    has come, once per RetryWake.key (kept across restarts). Why a batch pass starts is left in ``state.batch_cause``.
    ``login_ready``: a job waits for a Kite login AND market-data says the session is verified (T-3568): one pass,
    not while ``batch_running`` (kept for the next tick), at most once every LOGIN_WAKE_MINUTES, never in the day hold.
    ``test_day_waiting``: a Test-a-day request waits (T-1392); its worker starts outside the change freeze only.
    ``setup_test_waiting``: a Test-a-setup request waits (T-3103): the same, and one heavy run at a time.
    ``rebuild_requested_at``: when a deploy's waiting rebuild request was made, while no heavy run goes (T-3413):
    ``stale_rebuild`` outside the change freeze, never with a batch pass (running or due now), at most once every
    REBUILD_RETRY_MINUTES, and only when ``rebuild_plan`` says start (owner 17 Nov 2026; its pool in
    ``state.rebuild_workers``).
    ``rebuild_running``: that run goes; a batch pass refused meanwhile (``state.batch_after_rebuild``) waits for it.
    P0 (18 Nov 2026): ``reread_complete(session)`` says the session's settled-close re-read is COMPLETE (its record on
    disk; default: this loop saw it exit 0); ``rebuild_held`` is why a replay may not start now (``rebuild_hold``);
    ``reread_blocked``: a Test-a-day, Test-a-setup or rebuild runs, so the re-read waits (its retry is not spent). A
    re-read due now goes first: no rebuild, Test-a-day or Test-a-setup starts in the same tick."""
    now = now.astimezone(IST)
    today, clock = now.date(), now.time()
    times = SCHEDULE.on(today)
    open_day = session_day(today)
    actions: list[str] = []
    if state.started_at is None:
        state.started_at = now
        # Slots before the start are covered by the on-start run.
        state.batch_slots_done.update((today, slot) for slot in times.batch_slots if slot <= clock)
    batch_slots = [slot for slot in times.batch_slots if open_day and slot <= clock
                   and (today, slot) not in state.batch_slots_done]
    on_start = (not state.batch_on_start_done and not day_held(now)
                and (now - state.started_at).total_seconds() >= BATCH_START_DELAY_MINUTES * 60)
    first = times.batch_slots[0] if times.batch_slots else None
    held = open_day and (first is None or times.retry_hold_start <= clock < first)
    retry_due = (retry is not None and retry.at <= now and not held and retry.key not in state.retries_done)
    if retry_due:
        state.retries_done[retry.key] = now.isoformat()
    relogin = (login_ready and not batch_running and not day_held(now)
               and (state.login_wake_at is None
                    or (now - state.login_wake_at).total_seconds() >= LOGIN_WAKE_MINUTES * 60))
    if relogin:
        state.login_wake_at = now
    after_rebuild = state.batch_after_rebuild and not rebuild_running and not batch_running
    if after_rebuild:
        state.batch_after_rebuild = False
    if batch_slots or on_start or retry_due or relogin or after_rebuild:
        actions.append("batch")
        causes = [f"slot {slot:%H:%M}" for slot in batch_slots] + (["startup"] if on_start else [])
        if retry_due:
            causes.append(f"retry {retry.job}@{retry.session} (due {retry.at.isoformat()})")
        if relogin:
            causes.append("login")
        if after_rebuild:
            causes.append("after the deploy rebuild")
        state.batch_cause = "; ".join(causes)
        state.batch_on_start_done = True
        state.batch_slots_done.update((today, slot) for slot in batch_slots)
    if open_day:
        passed = [slot for slot in BAN_SLOTS if slot <= clock and (today, slot) not in state.ban_slots_done]
        if passed:                               # one run covers every slot missed so far today
            actions.append("ban_list")
            state.ban_slots_done.update((today, slot) for slot in passed)
        # T-2284: the previous session's combined OI file before the pre-open; a slot missed while the container was
        # down runs once on start (the job skips when that file's rows are already stored)
        missed = [slot for slot in times.combined_oi_slots
                  if slot <= clock and (today, slot) not in state.combined_oi_slots_done]
        if missed:
            actions.append("combined_oi")
            state.combined_oi_slots_done.update((today, slot) for slot in missed)
    window = times.aiad_window
    in_session = open_day and window is not None and window[0] <= clock < window[1]
    every = SCHEDULE.aiad_session_minutes if in_session else SCHEDULE.aiad_other_minutes
    if state.aiad_intake_at is None or (now - state.aiad_intake_at).total_seconds() >= every * 60:
        actions.append("aiad_intake")            # T-1206: ai's knowledge intake at its cadence
        state.aiad_intake_at = now
    if gift_due(now, state) is not None:
        actions.append("gift_nifty")             # T-2764: a fixed GIFT NIFTY read (state.gift_running names it)
    done = reread_complete or (lambda session: state.close_reread_done == session)
    if not reread_blocked and close_reread_due(now, state):
        actions.append("day_close_reread")       # T-3186
    if watchlist_settled_due(now, state, done):
        actions.append("watchlist_settled")      # T-3190
    if provisional_due(now, state):
        actions.append("watchlist_provisional")  # owner 11 Nov 2026
    if recording_day(today) and times.recorder is not None:
        starts = state.recorder_starts.get(today, 0)
        start, stop = times.recorder
        if start <= clock < stop and not state.recorder_running and starts < RECORDER_MAX_STARTS:
            actions.append("recorder")
            state.recorder_starts[today], state.recorder_running = starts + 1, True
    if "day_close_reread" in actions:   # P0: the settled closes go in before anything reads them
        pass
    elif (test_day_waiting or setup_test_waiting) and not shared.session.change_freeze(now)["held"]:
        actions.append("test_day" if test_day_waiting else "setup_test")
    elif (rebuild_requested_at is not None and rebuild_held is None and not rebuild_running and not batch_running
          and "batch" not in actions
          and (state.rebuild_at is None or (now - state.rebuild_at).total_seconds() >= REBUILD_RETRY_MINUTES * 60)
          and (not shared.session.change_freeze(now)["held"] or shared.session.rebuild_in_session_today(now))):
        start, workers, _ = rebuild_plan(now, rebuild_requested_at)
        if start:
            actions.append("stale_rebuild")   # T-3413 (a Test-a-day / Test-a-setup request goes first)
            state.rebuild_at, state.rebuild_workers = now, workers
    return actions


REBUILD_OFF_LINE = ("backtest results are from the previous build and stay in use, labelled; a deploy no longer starts "
                    "the rebuild (loop.stale_rebuild.on_deploy is false): run it by hand when you decide, "
                    "python -m backtest.core.stale_check --rebuild --force (off-market)")


def rebuild_plan(now: datetime, requested_at: datetime) -> tuple[bool, int | None, str]:
    """Owner 17 Nov 2026: whether a deploy's waiting rebuild starts at ``now`` (start, its pool: the quiet workers or
    None for the normal pool, and the plain line the jobs log shows). On a session day (``session_day``) from the morning
    cut-off (loop.stale_rebuild.not_after_ist, shared.session) to the first batch slot: a request made before the cut-off
    starts with the normal pool before the day hold, any other waits for the after-close chain. Otherwise (the night,
    or a day with no session): the quiet rule, once the request is ``quiet_minutes`` old (a new deploy restarts it).
    Owner 19 Nov 2026: with ``loop.stale_rebuild.on_deploy`` false it never starts (the request is only a record that the
    rules changed); the owner runs ``stale_check --rebuild --force`` by hand."""
    now, requested_at = now.astimezone(IST), requested_at.astimezone(IST)
    if not SCHEDULE.rebuild_on_deploy:   # owner 19 Nov 2026: loop.stale_rebuild.on_deploy false: only a hand-started rebuild
        return False, None, REBUILD_OFF_LINE
    if shared.session.rebuild_in_session_today(now):   # owner 18 Nov 2026: today's dated exception, the full pool now
        return True, None, "backtest results are from the previous build; the rebuild runs now (the owner's exception for today)"
    today, quiet = now.date(), timedelta(minutes=SCHEDULE.rebuild_quiet_minutes)
    times = SCHEDULE.on(today)
    cut = SCHEDULE.rebuild_cutoff_on(today) if session_day(today) and times.batch_slots else None
    old = "backtest results are from the previous build; "
    if cut is not None and cut <= now.time() < times.batch_slots[0]:
        if requested_at < datetime.combine(today, cut, IST) and now.time() < times.day_hold_start:
            return True, None, old + "the rebuild starts now (the morning cut-off)"
        return False, None, old + f"the rebuild runs in the after-close chain at about {times.batch_slots[0]:%H:%M}"
    if now - requested_at >= quiet:
        return True, SCHEDULE.rebuild_quiet_workers, old + "the rebuild starts now (no deploy for a while)"
    nxt = today + timedelta(days=1)
    nxt_cut = (cut if cut is not None and now.time() < cut else
               SCHEDULE.rebuild_cutoff_on(nxt) if session_day(nxt) else None)
    hours = f"{SCHEDULE.rebuild_quiet_minutes / 60:g} hour" + ("s" if SCHEDULE.rebuild_quiet_minutes != 60 else "")
    return False, None, (old + f"the rebuild starts at about {requested_at + quiet:%H:%M} (no deploy for {hours})"
                         + (f" or at {nxt_cut:%H:%M} at the latest" if nxt_cut is not None else ""))


def rebuild_hold(root, now: datetime) -> str | None:
    """P0 (owner review brief 18 Nov 2026): why a deploy's rebuild may not start at ``now``, in plain words, else None.
    The settled-close dependency (backtest.core.input_guard.replay_wait: the re-read's own COMPLETE record on disk), with
    a window that ended without it holding until today's first after-close slot (the chain's fetch reads that session
    again before its own replay), and the input lock: a replay or the re-read holding it (a rebuild left running across a
    loop restart never gets a twin). No data root: None (the rebuild reports that itself)."""
    if root is None:
        return None
    from backtest.core import input_guard
    now = now.astimezone(IST)
    times = SCHEDULE.on(now.date())
    until = (datetime.combine(now.date(), times.batch_slots[0], IST)
             if session_day(now.date()) and times.batch_slots else None)
    try:
        wait = input_guard.replay_wait(root, now, expired_until=until)
        found = None if wait else input_guard.holder(root)
    except OSError as exc:   # unreadable stores: never a start on a guess
        return f"the backtest input stores cannot be read now ({type(exc).__name__})"
    if wait:
        return wait
    if found:
        return f"the backtest input stores are in use by {input_guard.holder_line(found, now)}"
    return None


def rebuild_hold_said(state: LoopState, held: str | None) -> str | None:
    """P0: the rebuild's settled-close wait for the jobs log, once per reason (None: unchanged or not held)."""
    if held == state.rebuild_held_said:
        return None
    state.rebuild_held_said = held
    return f"backtest rebuild waits: {held}" if held else None


def rebuild_said(state: LoopState, now: datetime, request: dict | None) -> str | None:
    """Owner 17 Nov 2026: the waiting state for the jobs log, in plain words: the line when it changed (once per request
    and plan), else None."""
    at = request_time(request)
    if at is None:
        return None
    line = rebuild_plan(now, at)[2]
    if line == state.rebuild_said:
        return None
    state.rebuild_said = line
    return line


def rebuild_wait_line(now: datetime | None = None) -> str:
    """Owner 17 Nov 2026: the deploy's plain line after it queued a rebuild (deploy/docker/Run-Docker.ps1)."""
    at = request_time(rebuild_waiting())
    if at is None:
        return "no backtest rebuild is waiting"
    return rebuild_plan(now or datetime.now(IST), at)[2]


def request_time(request: dict | None) -> datetime | None:
    """The request's ``requested_at`` as an aware time; None without one or when unreadable (it then waits for the
    morning cut-off or the after-close chain, never a start on a guess)."""
    try:
        at = datetime.fromisoformat(str((request or {}).get("requested_at")))
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


def rebuild_env(workers: int | None) -> dict | None:
    """The quiet run's pool, through the jobs runner (it passes its environment on) to backtest.core.incremental
    .worker_count (env MIA_BACKTEST_WORKERS; the container's memory cap still applies). None = the normal pool."""
    if not workers:
        return None
    from backtest.core.incremental import WORKERS_ENV
    return {**os.environ, WORKERS_ENV: str(workers)}


def rebuild_session(planner, now: datetime) -> date:
    """T-3413: the session a deploy's rebuild is recorded for: backtest_stale_rebuild's newest due session (the runner's
    own planner), else the previous session (shared.session)."""
    job = next((j for j in planner.settings.jobs if j.name == REBUILD_JOB), None) if planner is not None else None
    due = planner.due_sessions(job, now) if job is not None else []
    return due[-1] if due else shared.session.previous_session(now.astimezone(IST).date())


def rebuild_command(session: date) -> list[str]:
    return [*STALE_REBUILD[1], "--force-session", session.isoformat(), "--cause", "deploy rebuild"]


def rebuild_waiting() -> dict | None:
    """T-3413: the deploy's queued rebuild request (read-only; unreadable = none)."""
    from backtest.core import stale_check
    try:
        root = stale_check.request_root()
        return stale_check.rebuild_request(root) if root is not None else None
    except OSError:
        return None


def rebuild_finished(state: LoopState, code: int) -> None:
    """T-3413: the run ended. A busy jobs lock keeps the request (asked again later); any other end removes the request
    it ran, never a newer one."""
    claim, state.rebuild_claim = state.rebuild_claim, None
    if code == EXIT_BUSY:
        return
    from backtest.core import stale_check
    try:
        root = stale_check.request_root()
        if root is not None:
            stale_check.clear_rebuild_request(root, claim)
    except OSError:
        pass   # the request stays; the next run finds the cache CURRENT and exits at once (one hash)


def batch_finished(state: LoopState, code: int, rebuild_running: bool) -> None:
    """T-3413: a batch pass refused on the jobs lock while the deploy's rebuild ran starts again once it ends."""
    if code == EXIT_BUSY and rebuild_running:
        state.batch_after_rebuild = True


def close_reread_due(now: datetime, state: LoopState) -> bool:
    """T-3186: the day-close re-read starts inside ``shared.session.day_close_reread_due`` while it has not finished for
    that session, every CLOSE_REREAD_RETRY_MINUTES (the job asks market-data: until the owner's login it reads nothing)."""
    session = shared.session.day_close_reread_due(now)
    if session is None or session == state.close_reread_done:
        return False
    if state.close_reread_at is not None and (now - state.close_reread_at).total_seconds() < CLOSE_REREAD_RETRY_MINUTES * 60:
        return False
    state.close_reread_session, state.close_reread_at = session, now
    return True


def close_reread_finished(state: LoopState, code: int) -> None:
    """T-3186: exit 0 ends it for that session; anything else is tried again while the window lasts."""
    if code == 0:
        state.close_reread_done = state.close_reread_session


def watchlist_settled_due(now: datetime, state: LoopState, reread_complete: Callable[[date], bool] | None = None) -> bool:
    """T-3190: the same window and retry as the re-read; the job says when ideas' settled scan is not saved yet. P0
    (18 Nov 2026): only once the backtest re-read of that session is COMPLETE (``reread_complete``; default: this loop
    saw it exit 0), so the list never ranks names on stores still being corrected (the retry is not spent)."""
    session = shared.session.day_close_reread_due(now)
    if session is None or session == state.watchlist_settled_done:
        return False
    done = reread_complete or (lambda day: state.close_reread_done == day)
    if not done(session):
        return False
    if state.watchlist_settled_at is not None and (now - state.watchlist_settled_at).total_seconds() < CLOSE_REREAD_RETRY_MINUTES * 60:
        return False
    state.watchlist_settled_session, state.watchlist_settled_at = session, now
    return True


def watchlist_settled_finished(state: LoopState, code: int) -> None:
    """T-3190: exit 0 ends it for that session; anything else is tried again while the window lasts."""
    if code == 0:
        state.watchlist_settled_done = state.watchlist_settled_session


def provisional_due(now: datetime, state: LoopState) -> bool:
    """Owner 11 Nov 2026: the provisional next-session list starts inside ``loop.provisional_watchlist`` [build, ready_by)
    on a VERIFIED trading day (a holiday, weekend or UNKNOWN day: none), once it has not been built that day, every
    retry_minutes (the job exits 1 when the stored bars could not be read)."""
    local = now.astimezone(IST)
    today = local.date()
    window = SCHEDULE.provisional_on(today)
    if window is None or not recording_day(today) or state.provisional_done == today:
        return False
    if not window[0] <= local.time() < window[1]:
        return False
    if state.provisional_at is not None and state.provisional_at.date() == today and \
            (local - state.provisional_at).total_seconds() < SCHEDULE.provisional_retry_minutes * 60:
        return False
    state.provisional_at = local
    return True


def provisional_finished(state: LoopState, code: int) -> None:
    """Owner 11 Nov 2026: exit 0 (built, kept, or outside the session) ends it for the day; anything else is tried again
    while the window lasts."""
    if code == 0 and state.provisional_at is not None:
        state.provisional_done = state.provisional_at.date()


def test_day_waiting() -> bool:
    """T-1392: a Test-a-day request waits for the worker (read-only look at the spool; unreadable = no). T-3784: first
    the jobs container clears a RUNNING mark whose process a restart ended, so it never refuses the button's run."""
    from backtest.sandbox import day_runs
    try:
        day_runs.clear_stale()
        return bool(day_runs.waiting())
    except OSError:
        return False


def setup_test_waiting() -> bool:
    """T-3103: a Test-a-setup request waits for the worker (read-only look at the spool; unreadable = no)."""
    from backtest import setup_runs
    try:
        return bool(setup_runs.waiting())
    except OSError:
        return False


def aiad_intake_event(state: LoopState, code: int) -> tuple | None:
    """T-1206: what the loop logs for a finished intake run: AI off (exit AI_OFF) once until AI answers again, never an
    incident; any other finish as a normal action finish."""
    from jobs.ai_intake import AI_OFF
    if code == AI_OFF:
        if state.aiad_off:
            return None
        state.aiad_off = True
        return ("scheduler_action_skipped", {"action": "aiad_intake", "reason": "ai_off"})
    state.aiad_off = False
    return ("scheduler_action_finished", {"action": "aiad_intake", "exit": code})


def main() -> int:  # pragma: no cover - process supervision; due_actions carries the schedule logic
    from shared.observability.client import configure
    telemetry = configure("BATCH_SCHEDULER")
    _emit = telemetry.emit
    state = LoopState()
    commands = dict((BATCH, BAN, AIAD_INTAKE, COMBINED_OI, TEST_DAY, SETUP_TEST, GIFT_NIFTY, CLOSE_REREAD, WATCHLIST_SETTLED,
                     WATCHLIST_PROVISIONAL))
    running: dict[str, subprocess.Popen] = {}
    from shared.observability.client import set_busy
    set_busy(lambda: busy_words(running))   # T-4071: the heartbeat names what runs, never 'nothing to report'
    try:
        from jobs.jobs import load_settings
        state_file = load_settings().state_file
    except Exception:  # noqa: BLE001 - bad config: the batch run itself reports it; slots still run
        state_file = None
    if state_file is not None:   # owner brief 10 Nov (P0): the retry dedup of the last run
        problem = load_memory(memory_path(state_file), state)
        if problem:
            _emit("scheduler_memory_ignored", level="WARNING", path=str(memory_path(state_file)), reason=problem)
    # T-1640: before any batch, the one-time copy of the files the batches used to write into other services' volumes
    # (never deletes a source, never overwrites a target). A failed copy refuses the start: an empty batch state would
    # re-run every missed session. The keeper holds the WAL files of the stores read from read-only mounts.
    from jobs import store_move
    moved = store_move.run()
    _emit("jobs_store_move", state=moved["state"], level="ERROR" if moved["state"] == "failed" else "INFO",
          **{f"{name}_status": entry["status"] for name, entry in (moved.get("moves") or {}).items()})
    if moved["state"] == "failed":
        print(json.dumps(moved, indent=1), file=sys.stderr, flush=True)
        return 1
    keeper = store_move.WalKeeper(store_move.read_only_wal_paths())   # T-3801: + jump risk, company research
    _emit("scheduler_started", start_delay_minutes=BATCH_START_DELAY_MINUTES, orchestrator=ORCHESTRATOR_URL)
    # T-1002: the shared supervisor's failure streak (shared/observability/supervisor.py) turns ticks that fail again and again
    # (for example a Popen that cannot start, an unwritable heartbeat) into ONE Operations incident, cleared by the
    # next good tick. A failed tick is logged with its error class and the loop goes on.
    import logging
    from shared.observability.supervisor import Supervisor
    from ideas import clock as engine_clock
    supervisor = Supervisor(record=lambda event, data: _emit(event, **{"level": "ERROR", **data}), clock=engine_clock)
    supervisor.announce()
    while True:
        try:
            keeper.refresh()
            tick(state, running, commands, state_file, _emit)
            supervisor.report("scheduler_loop")
            now = datetime.now(IST)   # T-2162: one incident while the recorder is silent in session
            supervisor.report(RECORDER_WORKER, recorder_silence(now, recorder_last_write(now.date())))
        except Exception as error:  # noqa: BLE001 - logged + counted; one bad tick never ends the schedule
            logging.getLogger(__name__).warning("scheduler_tick_failed", exc_info=True,
                                                extra={"error_class": type(error).__name__})
            supervisor.report("scheduler_loop", error)
        time_mod.sleep(30)


# T-3872 (Logs sweep 17 Nov, still true 19 Nov 06:26-08:13 IST in the jobs log: '{"status": "OK", "observed": 0,
# "indexed": 0}' every 30 minutes, the GIFT NIFTY and settled-close answers as raw JSON): T-3647 put a job's printed data
# in words only for jobs started through the runner (jobs.runner.subprocess_executor). The loop's own actions (the AI
# news intake, GIFT NIFTY, the settled-close re-read, the watchlists, the session recorder, ...) were started with
# their stdout inherited, so their JSON went to `docker logs` as printed. They now pass the same relay
# (jobs.plain_output). The two actions that are `jobs.cli run` keep their stdout: the runner relays each of its jobs.
RUNNER_ACTIONS = ("batch", "stale_rebuild")
ACTION_NAMES = {"aiad_intake": "ai_news_intake", "recorder": "session_recorder"}   # the words of the owner line


def start_action(name: str, command: list[str], env: dict | None = None, *, output_dir: Path | None = None,
                 popen=subprocess.Popen, out=None):
    """Start one loop action; its printed data reaches the container's log in words (raw in ``output_dir``)."""
    if name in RUNNER_ACTIONS:
        return popen(command, **({"env": env} if env else {}))
    import threading

    from jobs import plain_output
    from jobs.runner import _relay_stdout
    from shared.observability.container_stream import RELAYED_ENV
    # RELAYED_ENV: its stdout is piped here, so the action never mirrors a stream to PID 1 itself (no line twice);
    # its stderr stays the container's own
    process = popen(command, env={**(env or os.environ), RELAYED_ENV: "1"}, stdout=subprocess.PIPE)
    label = ACTION_NAMES.get(name, name)
    relay = plain_output.Relay(label, Path(output_dir) / f"{label}.log" if output_dir else None, closing_line=False)
    sink = getattr(out or sys.stdout, "buffer", None) or open(os.devnull, "wb")
    reader = threading.Thread(target=_relay_stdout, args=(process.stdout, sink, relay), name=f"relay-{name}", daemon=True)
    reader.start()
    process.relay_reader = reader
    return process


def busy_words(running: dict) -> str | None:
    """T-4071: the jobs loop's heartbeat words while passes run (each running job logs its own progress line every few
    minutes, jobs.runner.PROGRESS_EVERY_S); None when nothing runs."""
    names = sorted(name.replace("_", " ") for name in running)
    if not names:
        return None
    return f"running: {', '.join(names)} (each running job prints its own progress)"


def tick(state: LoopState, running: dict, commands: dict, state_file, _emit) -> None:  # pragma: no cover
    rebuild_was_running = "stale_rebuild" in running
    for name, proc in list(running.items()):
        code = proc.poll()
        if code is not None:
            del running[name]
            if name == "aiad_intake":
                event = aiad_intake_event(state, code)
                if event:
                    _emit(event[0], **event[1])
                continue
            if name == "gift_nifty":
                gift_finished(state, code, datetime.now(IST))
            if name == "day_close_reread":
                close_reread_finished(state, code)
            if name == "watchlist_settled":
                watchlist_settled_finished(state, code)
            if name == "watchlist_provisional":
                provisional_finished(state, code)
            if name == "stale_rebuild":
                rebuild_finished(state, code)
            if name == "batch":
                batch_finished(state, code, rebuild_was_running)
            _emit("scheduler_action_finished", action=name, exit=code)
            if name == "recorder":
                state.recorder_running = False   # restarted next tick while inside its window
    now = datetime.now(IST)
    planner = make_planner() if state_file else None
    retry = earliest_retry(state_file, planner, now) if state_file else None
    # T-3568: market-data's Kite state is read only while a job waits for the login
    login_ready = bool(state_file) and login_waiting(state_file, now, planner) and login_verified() is True
    # T-3103 / T-3413: one heavy run at a time (a Test-a-day, a Test-a-setup, or the deploy's rebuild); P0 (18 Nov 2026):
    # never beside the settled-close re-read, in either direction
    readers = "test_day" in running or "setup_test" in running or "stale_rebuild" in running
    heavy = readers or "day_close_reread" in running
    request = rebuild_waiting() if not heavy and "batch" not in running else None
    root = data_root_or_none()
    held = rebuild_hold(root, now) if request is not None else None
    held_line = rebuild_hold_said(state, held) if request is not None else None
    if held_line:
        _emit("backtest_rebuild_waiting", requested_at=request.get("requested_at"), line=held_line)
    said = rebuild_said(state, now, request)
    if said:
        _emit("backtest_rebuild_waiting", requested_at=request.get("requested_at"), line=said)
    at = request_time(request) if request is not None else None
    if request is not None and at is None:   # unreadable time: treated as made long ago, so the cut-off / chain rules hold
        at = now - timedelta(days=1)
    remembered = dict(state.retries_done)
    for name in due_actions(now, state, retry, login_ready, not heavy and test_day_waiting(),
                            not heavy and setup_test_waiting(), batch_running="batch" in running,
                            rebuild_requested_at=at, rebuild_running="stale_rebuild" in running,
                            reread_complete=reread_record_check(root), rebuild_held=held, reread_blocked=readers):
        if name in running:                  # a long batch is still going: the next tick catches up
            _emit("scheduler_action_skipped", action=name, reason="still_running",
                  **({"cause": state.batch_cause} if name == "batch" else {}))
            continue
        command = (recorder_command(now.date()) if name == "recorder"
                   else gift_command(state.gift_running[0]) if name == "gift_nifty" and state.gift_running
                   else batch_command(commands[name], state.batch_cause) if name == "batch"
                   else rebuild_command(rebuild_session(planner, now)) if name == "stale_rebuild"
                   else commands[name])
        if command is None:
            continue
        if name == "stale_rebuild":
            state.rebuild_claim = request.get("requested_at")
        _emit("scheduler_action_started", action=name, **({"cause": state.batch_cause} if name == "batch" else {}),
              **({"requested_at": state.rebuild_claim, "version": request.get("version"),
                  "workers": state.rebuild_workers or "normal pool"} if name == "stale_rebuild" else {}))
        env = rebuild_env(state.rebuild_workers) if name == "stale_rebuild" else None
        running[name] = start_action(name, command, env,
                                     output_dir=Path(state_file).parent / "job-output" if state_file else None)
    if state_file and dict(state.retries_done) != remembered:
        try:
            save_memory(memory_path(state_file), state, now)
        except OSError as exc:   # the dedup still holds in memory; a restart may repeat one pass (the old behaviour)
            _emit("scheduler_memory_unsaved", level="WARNING", path=str(memory_path(state_file)),
                  reason=type(exc).__name__)
    if state_file:   # T-3004: the scheduler view the ideas service's batch reads use (it never imports jobs)
        try:
            from jobs import scheduler_view
            scheduler_view.write(now)
        except Exception as exc:  # noqa: BLE001 - the readers then say the job state is unreadable, never healthy
            _emit("scheduler_view_unwritten", level="WARNING", reason=type(exc).__name__)
        try:   # T-3004: the backtest lookup view the ideas service's evidence reads use (it never imports backtest)
            from backtest.core import lookup
            lookup.write_view()
        except Exception as exc:  # noqa: BLE001 - the readers then say the backtest is not available, never a figure
            _emit("backtest_lookup_view_unwritten", level="WARNING", reason=type(exc).__name__)
    HEARTBEAT.write_text(datetime.now(IST).isoformat(timespec="seconds"))


def data_root_or_none():
    """This container's replay data root (the request's own), else None; never breaks a tick."""
    from backtest.core import stale_check
    try:
        return stale_check.request_root()
    except Exception:  # noqa: BLE001 - no root: the re-read and the rebuild report it themselves
        return None


def reread_record_check(root) -> Callable[[date], bool]:
    """P0: the settled-close re-read is COMPLETE for a session by its own record on disk (survives a loop or container
    restart); no data root = never complete."""
    from backtest.core import input_guard
    if root is None:
        return lambda _session: False

    def done(session: date) -> bool:
        try:
            return input_guard.reread_complete(root, session)
        except OSError:
            return False
    return done


def batch_command(command: list[str], cause: str | None) -> list[str]:
    """The batch pass with the reason it was started (jobs.cli run --cause), logged with its plan."""
    return [*command, "--cause", cause] if cause else list(command)


def make_planner():
    """The runner's read-only planner (jobs.eligibility) over the current config; None when the config cannot be read
    (the batch run itself reports it; the slots still run)."""
    try:
        from jobs.eligibility import Planner
        from jobs.jobs import load_settings
        return Planner(load_settings())
    except Exception:  # noqa: BLE001 - never breaks a tick
        return None


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
