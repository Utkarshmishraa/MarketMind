"""Run due jobs for recent trading sessions, recording per-job per-session results (missed-job recovery).

Rules:
- A job is due for a session once `job.due_at(session)` has passed (IST, exchange calendar).
- Each run looks at the last `recovery_sessions` sessions; `catch_up: each` runs every one not yet
  SUCCEEDED (oldest first), `catch_up: latest` only the newest due session.
- A SUCCESS is final: the job is never run again for that session unless forced.
- A missing module is SKIPPED with a reason (not a failure) and re-checked on the next run.
- T-252: a `require_output` job must report what it produced (shared.contracts.batch_result); exit 0 with nothing present
  is FAILED, and a job that cannot run yet (Kite blackout) is DEFERRED: not final, not an incident, retried next run.
- T-930: a FAILED job is not re-run on every pass. Per job and session: the first pass keeps its in-run retries,
  a transient failure gets at most len(retry_backoff_minutes) later passes (one attempt each, after a growing
  back-off), a permanent one (read-only folder, missing module, config error) stops at once; a stopped round starts
  again only when a newer session is due (jobs.retry_policy). The failure stays FAILED / INCIDENT.
- T-2063 (owner 26 Oct: one after-close chain): every job is due at the chain start of its session and one pass runs
  them in config order, each starting when the previous one ends, each under its own timeout; a failed job is recorded
  and the chain goes on. A kept-later step (``not_before``, e.g. the day bars' finality) is waited for inside the pass,
  at most ``chain_wait_max_minutes`` (longer: DEFERRED to a later pass); the jobs after it wait with it. A pass
  re-plans when its queue is empty, so a job that became due while the chain ran still runs in it.
- T-978: a night-hold job (schedule {..., hold: night}) never starts in the market-day hold (Kite blackout, minutes
  before the open) and is stopped when one begins (DEFERRED, not final; the next after-close chain runs it).
- T-1659: a failure because an internal service the job depends on was not running (DEPENDENCY_DOWN: name not
  resolved / connection refused) waits inside the pass for the service to come back and then tries again; when it
  stays down, later passes try every `dependency_retry_minutes` while the job's window is open (a night job: until the
  night hold; others: until the next live session opens). Those tries do not use up the job's attempts or back-off
  passes, and the failure is a WARNING until the window is missed (then an INCIDENT).
- T-1746: a job that stopped on a dead Kite login (exit 77) is LOGIN_NEEDED: no in-run retry, no back-off pass used,
  no timer; every later batch pass until its window ends (``retry_until``: a night job until the next market-day hold,
  so weekend night passes too) runs it again, so it succeeds at the first pass after the owner logs in. It stays an
  INCIDENT (the owner has to log in).
- T-3568: such a record is HELD (not run, no attempt counted) while market-data says the Kite session is not verified
  (``login_probe``, retry_policy.login_verified); an exit 77 counts no attempt either. The loop starts a pass once the
  session is verified.
- T-3407 (12 Nov 2026: kite_archive exit -9 x4 while a deploy's stale-cache rebuild filled the jobs container's 4.5 GB):
  one heavy job at a time. A ``memory_heavy`` job does not start while a backtest run computes in the container
  (``backtest_busy``); any job killed by SIGKILL (exit -9 / 137) while one computes was the memory cap, not its own fault.
  Both are DEFERRED with failure class HEAVY_BUSY and a ``next_attempt_at`` every ``dependency_retry_minutes`` (no
  back-off pass used, no incident); the loop wakes for it (jobs.eligibility) and the job runs once that run has ended,
  the same night, instead of a stopped round. A kill with no backtest running stays a TRANSIENT failure as before.
- State is written after every job, atomically, under an exclusive lock so the timer and the on-boot
  recovery run cannot overlap.
"""
from __future__ import annotations

import functools
import importlib.util
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time as _time
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

import shared.session
from jobs import eligibility, plain_output
from shared.contracts import batch_result as job_result
from shared.observability.container_stream import RELAYED_ENV
from jobs import retry_policy
from jobs.jobs import (IST, CORE_ROOT, ExchangeCalendar, Job, Settings, night_hold_reason,
                                  night_hold_starts, not_before_at)
from backtest.kite_session import EXIT_KITE_SESSION, MESSAGE as KITE_SESSION_MESSAGE

log = logging.getLogger("batch_scheduler")

SUCCESS, FAILED, TIMEOUT, SKIPPED, DEFERRED = "SUCCESS", "FAILED", "TIMEOUT", "SKIPPED", "DEFERRED"
# T-978: Kite access tokens expire at 6 AM the next day (Kite Connect v3 docs, "User / Login flow":
# https://kite.trade/docs/connect/v3/user/ , read 17 Oct 2026), so a job caught up after that needs a new login.
KITE_TOKEN_EXPIRY_IST = (6, 0)
# T-216: severity of telemetry events. ERROR records reach the Operations collector as incidents, WARNING as
# warnings; everything else stays INFO.
EVENT_LEVELS = {"batch_job_failed": logging.ERROR, "batch_calendar_unverified": logging.WARNING,
                "batch_state_corrupt": logging.WARNING}
EXIT_OK, EXIT_FAILED, EXIT_CONFIG, EXIT_BUSY = 0, 1, 2, 75


# T-2063: where a deferred heavy job runs next (no night slot any more: the next after-close chain, or the recovery pass)
NEXT_CHAIN = "it runs in the next after-close chain"


class LockBusy(RuntimeError):
    pass


@dataclass
class Outcome:
    job: str
    session: str
    status: str
    attempts: int
    exit_code: int | None
    reason: str | None
    started_at: str
    finished_at: str
    result: str | None = None      # what the job said it produced (T-252), e.g. "backfill 37% ... 4 night(s) left"
    # T-930: retry round of this (job, session): passes run in it, failure class, when the next pass may run (None =
    # not before the next session when stopped), and the newest due session when the round started.
    passes: int = 0
    failure_class: str | None = None
    next_attempt_at: str | None = None
    stopped: bool = False
    round_session: str | None = None
    rounds: int = 1                   # T-4393: stopped rounds restarted on newer sessions, this one included
    retry_status: str | None = None   # plain words: "stopped after N attempt(s): ...; will try again ..."
    plain_reason: str | None = None   # T-1659: the failure in plain words when it has a known cause (DEPENDENCY_DOWN)
    retry_until: str | None = None    # T-1746: LOGIN_NEEDED: later passes run the job again until then (no timer)


def backtest_busy() -> str | None:
    """T-3407: plain words for the backtest run computing in this container now (a stale-cache rebuild with its progress,
    or another run holding the run lock: backtest.core.stale_check.rebuild_running, both flocks), else None. Unreadable
    config or no data root: None (the job runs; this guard never blocks on a guess)."""
    try:
        from backtest.core import data_root, load_config, run_wait, stale_check
        root = data_root(load_config())
        if root is None or not stale_check.rebuild_running(root):
            return None
        return run_wait.holder_line(root)
    except Exception:  # noqa: BLE001 - an advisory probe: never fails or holds a job
        return None


def module_available(module: str) -> tuple[bool, str | None]:
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError) as exc:
        return False, f"module {module} not importable: {type(exc).__name__}"
    return (True, None) if found else (False, f"module {module} not installed yet")


REBUILD_JOB_NAME = "backtest_stale_rebuild"   # owner 18 Nov 2026: the one job the dated in-session exception covers
REBUILD_IN_SESSION_TIMEOUT_S = 8 * 3600   # owner 18 Nov 2026: a whole rebuild on the dated exception, never cut at the 90-min night timeout
STDERR_TAIL_LINES = 60
PROGRESS_EVERY_S = 300.0   # owner 17 Nov 2026: a running job is never silent longer than this (T-4071)


def _tee(stream, sink, tail: deque, seen: dict | None = None, clock: Callable[[], float] = _time.monotonic) -> None:
    """Copy the child's stderr to ours line by line as it arrives (the journal / docker logs still get all of it) and
    keep the last lines for the failure classification (T-930); ``seen``: the newest line and when it came (T-4071)."""
    try:
        for raw in iter(stream.readline, b""):
            try:
                sink.write(raw)
                sink.flush()
            except (OSError, ValueError):
                pass
            text = raw.decode("utf-8", "replace")
            tail.append(text)
            if seen is not None and text.strip():
                seen["line"], seen["at"] = text.strip(), clock()
    finally:
        stream.close()


def _relay_stdout(stream, sink, relay: plain_output.Relay) -> None:
    """T-3647: the child's stdout as it arrives, its printed data in words (jobs.plain_output)."""
    def say(lines: list[str]) -> None:
        try:
            for line in lines:
                sink.write((plain_output.with_level(line) + "\n").encode("utf-8", "replace"))
            sink.flush()
        except (OSError, ValueError):
            pass
    try:
        for raw in iter(stream.readline, b""):
            say(relay.feed(raw.decode("utf-8", "replace")))
    finally:
        say(relay.close())
        stream.close()


def _session_of(argv: list[str]) -> str:
    for flag in ("--session", "--force-session"):
        if flag in argv and argv.index(flag) + 1 < len(argv):
            return argv[argv.index(flag) + 1]
    return next((a for a in argv if len(a) == 10 and a[4] == "-" and a[7] == "-"), "")


def progress_fields(job: str, argv: list[str], ran_s: float, limit_s: float, seen: dict, now: float) -> dict:
    """T-4071 (owner 17 Nov 2026: "no container runs without logs"): the plain still-running line's fields: the job,
    its session, minutes so far of its limit, and its newest line with its age (or that it printed none yet)."""
    line = str(seen.get("line") or "")
    if line:
        age = max(0.0, now - float(seen.get("at") or now))
        last = f"its newest line, {age / 60:.0f} min ago: {line[:160]}"
    else:
        last = "it has printed no line yet"
    return {"job": job.replace("_", " "), "session": _session_of(argv) or "today", "minutes": round(ran_s / 60),
            "limit_min": round(limit_s / 60), "last": last}


def subprocess_executor(job: Job, argv: list[str], timeout: float, *, popen: Callable | None = None,
                        clock: Callable[[], float] = _time.monotonic, every_s: float = PROGRESS_EVERY_S,
                        output_dir: Path | None = None) -> tuple[int | None, str | None, str | None]:
    """Run `python -m module argv` from the core/ folder; output goes to the journal as it arrives. Kills the whole
    process group on timeout. Returns (exit code or None, reason, last lines of stderr). T-4071: while it runs, one
    plain 'still running' line every ``every_s`` (owner 17 Nov 2026: no job runs without logs). T-3647: its stdout
    passes through jobs.plain_output (printed data in words; the raw data in ``output_dir/<job>.log``)."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(CORE_ROOT), os.getenv("PYTHONPATH")])),
           RELAYED_ENV: "1"}   # T-3417: its stderr reaches ours (below), so the job never mirrors it to PID 1 itself
    posix = os.name == "posix"
    process = (popen or subprocess.Popen)([sys.executable, "-m", job.module, *argv], cwd=CORE_ROOT, env=env,
                                          start_new_session=posix, stderr=subprocess.PIPE, stdout=subprocess.PIPE)
    tail: deque = deque(maxlen=STDERR_TAIL_LINES)
    seen: dict = {}
    sink = getattr(sys.stderr, "buffer", None) or open(os.devnull, "wb")
    reader = threading.Thread(target=_tee, args=(process.stderr, sink, tail, seen, clock), daemon=True)
    reader.start()
    out_reader = None
    if getattr(process, "stdout", None) is not None:
        relay = plain_output.Relay(job.name, Path(output_dir) / f"{job.name}.log" if output_dir else None)
        out_sink = getattr(sys.stdout, "buffer", None) or open(os.devnull, "wb")
        out_reader = threading.Thread(target=_relay_stdout, args=(process.stdout, out_sink, relay), daemon=True)
        out_reader.start()
    started = clock()
    try:
        while True:
            left = timeout - (clock() - started)
            if left <= 0:
                raise subprocess.TimeoutExpired(job.module, timeout)
            try:
                code = process.wait(timeout=min(every_s, left))
                break
            except subprocess.TimeoutExpired:
                if clock() - started >= timeout:
                    raise
                _log_event("batch_job_progress", **progress_fields(job.name, argv, clock() - started, timeout, seen, clock()))
    except subprocess.TimeoutExpired:
        if posix:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            process.kill()
        process.wait()
        reader.join(timeout=5)
        if out_reader is not None:
            out_reader.join(timeout=5)
        return None, f"timed out after {int(timeout)}s", "".join(tail)
    reader.join(timeout=5)   # a grandchild still holding stderr open must not hang the chain
    if out_reader is not None:
        out_reader.join(timeout=5)
    return code, None if code == 0 else f"exit code {code}", "".join(tail)


class StateStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self, quarantine: bool = True) -> dict:
        # T-441 (01 F11): a missing file is a fresh start; an unreadable one is KEPT as `<name>.corrupt-<ts>` with a
        # WARNING event, never silently replaced by an empty state (that would re-run every recovered session).
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = None
        except OSError as exc:
            text = None
            _log_event("batch_state_corrupt", path=str(self.path), reason=f"unreadable: {type(exc).__name__}")
        data: dict = {}
        if text is not None:
            try:
                data = json.loads(text)
                if not isinstance(data, dict):
                    raise ValueError("state is not a JSON object")
            except ValueError as exc:
                if not quarantine:   # read-only callers (status) never move the file; the next locked run keeps it
                    _log_event("batch_state_corrupt", path=str(self.path), kept_as=None,
                               reason=f"invalid JSON (read-only, not moved): {exc}"[:200])
                    data = {}
                    data.setdefault("version", 1)
                    data.setdefault("jobs", {})
                    return data
                kept = self.path.with_name(f"{self.path.name}.corrupt-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}")
                try:
                    self.path.replace(kept)
                except OSError:
                    kept = None
                _log_event("batch_state_corrupt", path=str(self.path), kept_as=str(kept) if kept else None,
                           reason=f"invalid JSON: {exc}"[:200])
                data = {}
        data.setdefault("version", 1)
        data.setdefault("jobs", {})
        return data

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)

    @contextmanager
    def lock(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path.with_suffix(self.path.suffix + ".lock"), "a+")
        try:
            try:
                import fcntl
            except ImportError:  # Windows: tests only; the deployed runner is on Linux
                yield
                return
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise LockBusy("another jobs run holds the lock") from exc
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def advisory_jobs(conf_path: Path | None = None) -> set[str]:
    """T-342: batch jobs whose failure is a WARNING, not an incident (deploy/ops.conf ADVISORY_BATCH_JOBS; the
    environment variable of the same name overrides). Unreadable config = none advisory (fail towards INCIDENT)."""
    raw = os.getenv("ADVISORY_BATCH_JOBS")
    if raw is None:
        try:
            for line in (conf_path or CORE_ROOT.parent / "deploy" / "ops.conf").read_text(encoding="utf-8").splitlines():
                key, _, value = line.strip().partition("=")
                if key.strip() == "ADVISORY_BATCH_JOBS":
                    raw = value.split("#")[0].strip().strip('"').strip("'")
        except OSError:
            pass
    return set((raw or "").replace(",", " ").split())


def _seconds(started: str | None, finished: str | None) -> float | None:
    try:
        return round((datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds(), 1)
    except (TypeError, ValueError):
        return None


def _log_event(event: str, **fields) -> None:
    """Route a scheduler event through shared.observability (configured by the CLI) at its severity."""
    level = logging.WARNING if fields.get("severity") == "WARNING" else EVENT_LEVELS.get(event, logging.INFO)
    log.log(level, event, extra={"log_event": event, "log_fields": fields})


class Runner:
    def __init__(self, settings: Settings, *, executor: Callable = subprocess_executor,
                 module_check: Callable[[str], tuple[bool, str | None]] = module_available,
                 sleep: Callable[[float], None] = _time.sleep,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 emit: Callable[..., None] | None = None,
                 dependency_probe: Callable[[str], bool | None] = retry_policy.probe,
                 heavy_probe: Callable[[], str | None] = backtest_busy,
                 login_probe: Callable[[], bool | None] = retry_policy.login_verified):
        self.settings = settings
        if executor is subprocess_executor:   # T-3647: each job's raw printed data beside the state file
            executor = functools.partial(subprocess_executor, output_dir=Path(settings.state_file).parent / "job-output")
        self.calendar = ExchangeCalendar(settings.calendar_file)
        self.schedule = self.calendar.schedule   # the same schedule + calendar the trading-day answer uses
        self.planner = eligibility.Planner(settings, self.calendar)
        self.state = StateStore(settings.state_file)
        self.executor, self.module_check, self.sleep, self.clock = executor, module_check, sleep, clock
        self.emit = emit or _log_event
        self.dependency_probe = dependency_probe
        self.heavy_probe = heavy_probe
        self.login_probe = login_probe

    # ------------------------------------------------------------------ planning
    # Owner incident brief 10 Nov 2026 (P0): the plan is jobs.eligibility.Planner, the same read-only rule the
    # scheduler loop wakes by, so the loop never starts a pass for a record this runner would not run.
    def plan(self, now: datetime, state: dict, only: set[str] | None = None) -> list[tuple[Job, date]]:
        return self.planner.plan(now, state, only)

    def due_sessions(self, job: Job, now: datetime) -> list[date]:
        return self.planner.due_sessions(job, now)

    # ------------------------------------------------------------------ execution
    def in_live_window(self, now: datetime) -> bool:
        """R-095 / G8 #9: True while prices can move: shared.session.quiet_since is None from the earliest pre-open of a
        trading day (09:00; Muhurat 14:05) to its F&O close, and on any UNKNOWN / unverified day (fail closed: no
        Kite-heavy job runs on a day the calendar cannot answer)."""
        return shared.session.quiet_since(now, self.schedule) is None

    def seconds_to_live_window(self, now: datetime) -> float | None:
        """T-374 (M-007): seconds until the live window next opens (None if not within 4 days); 0 while open. The window
        can only open at a day's start (an UNKNOWN day) or at a trading day's earliest pre-open; each candidate is
        checked with the same quiet_since rule as in_live_window."""
        if self.in_live_window(now):
            return 0.0
        local = now.astimezone(IST)
        for ahead in range(0, 5):
            day = local.date() + timedelta(days=ahead)
            candidates = [datetime.combine(day, time.min, IST)]
            era = self.schedule.era_for(day)
            if era is not None:
                candidates.append(datetime.combine(day, shared.session.session_span(era.segments)[0], IST))
            for opens in candidates:
                if opens > now and self.in_live_window(opens):
                    return (opens - now).total_seconds()
        return None

    def live_opens_text(self, now: datetime) -> str:
        """The live window of ``now``'s day in words (pre-open to F&O close), or why it is held all day."""
        day = now.astimezone(IST).date()
        era = self.schedule.era_for(day)
        if self.calendar.is_trading_day(day) is not True or era is None:
            return "trading day not verified: held all day"
        return f"{shared.session.session_span(era.segments)[0]:%H:%M}-{self.settings.live_end_on(day):%H:%M} IST"

    def seconds_to_night_hold(self, now: datetime) -> float | None:
        """T-978: seconds until the next night hold begins (None if none within 4 days); 0 while one is on."""
        is_trading = self.calendar.is_trading_day   # G8 #9: tri-state; UNKNOWN keeps the holds on
        if night_hold_reason(self.settings, now, is_trading):
            return 0.0
        starts = night_hold_starts(self.settings, now, now + timedelta(days=4), is_trading)
        return (starts[0] - now).total_seconds() if starts else None

    DEPENDENCY_POLL_SECONDS = 30.0
    MAX_DEPENDENCY_RETRIES = 2   # per pass: a service that is "back" but still fails the job is not waited for again

    def window_end(self, job: Job, now: datetime) -> datetime | None:
        """T-1659: until when a DEPENDENCY_DOWN job may still be retried: a night-hold job until the next night hold, any
        other job until the next live session opens (the one after today's while it is open now)."""
        if job.night_hold:
            ahead = self.seconds_to_night_hold(now)
        else:
            ahead = self.seconds_to_live_window(now)
            if ahead == 0:   # inside the live window: until the session after this one opens
                local = now.astimezone(IST)
                end = datetime.combine(local.date(), self.settings.live_end_on(local.date()), IST)
                later = self.seconds_to_live_window(end + timedelta(minutes=1))
                return end + timedelta(minutes=1, seconds=later) if later is not None else None
        return now + timedelta(seconds=ahead) if ahead else None

    def wait_for_dependency(self, service: str, until: datetime | None) -> bool:
        """Poll the service every DEPENDENCY_POLL_SECONDS for at most dependency_wait_minutes (never past ``until``).
        True as soon as it answers; False when it stays down or its address is unknown (nothing to wait for)."""
        limit = self.clock() + timedelta(minutes=self.settings.dependency_wait_minutes)
        if until is not None:
            limit = min(limit, until)
        while True:
            answer = self.dependency_probe(service)
            if answer is None:
                return False
            if answer:
                return True
            remaining = (limit - self.clock()).total_seconds()
            if remaining <= 0:
                return False
            self.sleep(min(self.DEPENDENCY_POLL_SECONDS, remaining))

    def _run_one(self, job: Job, session: date, previous: dict | None, *, guard_live: bool = True,
                 latest_due: date | None = None, forced: bool = False, hold_heavy: bool = False) -> Outcome:
        started = self.clock()
        prev = previous or {}
        # T-930: continue the current retry round, or start a new one (first run, after a SUCCESS, a stopped round
        # whose next session is now due, a pre-T-930 record, or a deliberate --force-session).
        # T-1659: a DEPENDENCY_DOWN failure keeps its round (attempt count) without having used a pass.
        # T-1746: so does a LOGIN_NEEDED failure (a dead Kite login).
        carry = (not forced and (int(prev.get("passes") or 0) > 0
                                 or prev.get("failure_class") in (retry_policy.DEPENDENCY_DOWN,
                                                                  retry_policy.LOGIN_NEEDED))
                 and not prev.get("stopped") and prev.get("status") in (FAILED, TIMEOUT, DEFERRED, SKIPPED))
        if carry:
            prior_attempts, passes_before = int(prev.get("attempts") or 0), int(prev.get("passes") or 0)
            round_session = prev.get("round_session") or session.isoformat()
            rounds = int(prev.get("rounds") or 1)
        else:
            prior_attempts = int(prev.get("attempts") or 0) if prev.get("status") in (DEFERRED, SKIPPED) else 0
            passes_before, round_session = 0, (latest_due or session).isoformat()
            again = not forced and prev.get("status") in (FAILED, TIMEOUT)
            rounds = int(prev.get("rounds") or 1) + 1 if again else 1
        keep = {"passes": passes_before, "round_session": round_session, "rounds": rounds,
                "failure_class": prev.get("failure_class") if carry else None}
        # T-1307: a forced run skips the catch-up rules, but a Kite-heavy / CPU-heavy job still keeps the market-hours
        # guard (hold_heavy) unless --allow-market-hours was given.
        if ((guard_live or hold_heavy) and job.kite_heavy and self.in_live_window(started)
                and not (job.name == REBUILD_JOB_NAME and shared.session.rebuild_in_session_today(started))):
            # On-boot / Persistent catch-up during the live session must not compete with warm-up and the ideas
            # worker for Kite REST limits. DEFERRED is not final: the next run after the close picks it up.
            why = (f"live session open ({self.live_opens_text(started)}): "
                   "Kite history job deferred until after the close")
            if hold_heavy:
                why += ("; forced run refused: a heavy job in market hours slows the Desk (22 Oct backtest: monitor p50 7 s, "
                        "inbox p95 126 s). Add --allow-market-hours to run it anyway (logged)")
            return Outcome(job.name, session.isoformat(), DEFERRED, prior_attempts, None, why,
                           started.isoformat(), self.clock().isoformat(), **keep)
        if guard_live and job.night_hold:
            held = night_hold_reason(self.settings, started, self.calendar.is_trading_day)
            if held:
                # T-978: DEFERRED is not final and not an incident (the freshness check says it).
                why = f"heavy job not started: {held}; {NEXT_CHAIN}"
                return Outcome(job.name, session.isoformat(), DEFERRED, prior_attempts, None, why,
                               started.isoformat(), self.clock().isoformat(), **keep)
        if guard_live:
            wait_until, why_later = not_before_at(self.settings, job, session)
            if wait_until is not None and started < wait_until:
                # T-2063 / T-2098: a kept-later step waits for its time HERE, inside the chain, and then runs; only a
                # wait longer than chain_wait_max_minutes (or an unknown time) is DEFERRED to a later pass.
                if self.wait_for_step(job, session, wait_until, why_later):
                    started = self.clock()
                else:
                    when = ("an unknown time" if wait_until.year == 9999
                            else f"{wait_until.astimezone(IST):%d %b %H:%M} IST")
                    return Outcome(job.name, session.isoformat(), DEFERRED, prior_attempts, None,
                                   f"waits until {when} ({why_later}); a later pass runs it",
                                   started.isoformat(), self.clock().isoformat(), **keep)
        if job.memory_heavy:
            busy = self.heavy_probe()
            if busy:
                # T-3407: one heavy job at a time: never beside a backtest run in the same memory cap
                retry_at = self.clock() + timedelta(minutes=self.settings.dependency_retry_minutes)
                return Outcome(job.name, session.isoformat(), DEFERRED, prior_attempts, None,
                               f"not started: {busy} is using the jobs container's memory (one heavy job at a time); "
                               "it runs once that run has ended",
                               started.isoformat(), self.clock().isoformat(),
                               **{**keep, "failure_class": retry_policy.HEAVY_BUSY},
                               next_attempt_at=retry_at.isoformat(),
                               retry_status=retry_policy.heavy_busy_text(retry_at))
        if carry and prev.get("failure_class") == retry_policy.LOGIN_NEEDED and self.login_probe() is False:
            # T-3568: the Kite session is still not verified: hold the record as waiting for the login (not run, no
            # attempt counted, no pass used); the loop starts a pass once market-data says the session is verified
            window_end = self.window_end(job, started)
            return Outcome(job.name, session.isoformat(), FAILED, prior_attempts, prev.get("exit_code"),
                           prev.get("reason") or KITE_SESSION_MESSAGE, started.isoformat(), self.clock().isoformat(),
                           passes=passes_before, round_session=round_session, rounds=rounds,
                           failure_class=retry_policy.LOGIN_NEEDED,
                           retry_status=retry_policy.login_hold_text(window_end), next_attempt_at=None,
                           stopped=window_end is None, retry_until=window_end.isoformat() if window_end else None)
        ok, reason = self.module_check(job.module)
        if not ok:
            return Outcome(job.name, session.isoformat(), SKIPPED, prior_attempts, None, reason,
                           started.isoformat(), self.clock().isoformat(), **keep)
        status, code, attempts, detail, login_attempts = FAILED, None, 0, None, 0
        failure_class, permanent_why, stderr_tail = retry_policy.TRANSIENT, None, None
        result_file = self.state.path.parent / "results" / f"{job.name}_{session.isoformat()}.json"
        # The first pass of a round keeps the in-run retries; a later (back-off) pass is a single attempt.
        budget, attempt, dependency_retries, waited = (job.max_retries + 1 if passes_before == 0 else 1), 0, 0, False
        while attempt < budget:
            if attempt and not waited:
                self.sleep(self.settings.retry_delay_seconds)
            waited = False
            attempts += 1
            self.emit("batch_job_start", job=job.name, session=session.isoformat(), attempt=attempt + 1)
            attempt += 1
            result_file.unlink(missing_ok=True)
            previous_env = os.environ.get(job_result.ENV)
            os.environ[job_result.ENV] = str(result_file)
            timeout, capped, night_capped = float(job.timeout_seconds), False, False
            # owner 18 Nov 2026 ("make sure backtest finishes even if it takes some time in market hours today"): on the
            # dated exception the rebuild is neither capped at the session start nor at its night timeout
            in_session_rebuild = job.name == REBUILD_JOB_NAME and shared.session.rebuild_in_session_today(self.clock())
            if in_session_rebuild:
                timeout = max(timeout, REBUILD_IN_SESSION_TIMEOUT_S)
            if guard_live and job.night_hold and not in_session_rebuild:
                # T-978: a night-hold job yields at the next market-day hold (08:45 on a weekday), DEFERRED, never into it.
                to_hold = self.seconds_to_night_hold(self.clock())
                if to_hold is not None and to_hold < timeout:
                    if to_hold < 1:
                        status, reason = DEFERRED, f"heavy job: market-day hold started; {NEXT_CHAIN}"
                        break
                    timeout, night_capped = to_hold, True
            if (guard_live or hold_heavy) and job.kite_heavy and not in_session_rebuild:
                # M-007: a heavy job must yield at the window start. It is stopped when the window opens (DEFERRED,
                # not final); a job that cannot even finish a start-up before the open is not started.
                to_open = self.seconds_to_live_window(self.clock())
                if to_open is not None and to_open < timeout:
                    night_capped = False
                    if to_open < 1:
                        status, reason = DEFERRED, "live session about to open: Kite-heavy job deferred until after the close"
                        break
                    timeout, capped = to_open, True
            stderr_tail = None
            try:
                ran = self.executor(job, job.argv(session), timeout)
                code, reason = ran[0], ran[1]
                stderr_tail = ran[2] if len(ran) > 2 else None
            except OSError as exc:
                code, reason = None, f"could not start: {type(exc).__name__}"
            finally:
                if previous_env is None:
                    os.environ.pop(job_result.ENV, None)
                else:
                    os.environ[job_result.ENV] = previous_env
            if capped and code is None and reason and reason.startswith("timed out"):
                status, reason = DEFERRED, "stopped at the live-session open: Kite-heavy job resumes after the close"
                break
            if night_capped and code is None and reason and reason.startswith("timed out"):
                status, reason = DEFERRED, f"heavy job stopped at the market-day hold; {NEXT_CHAIN}"
                break
            if code == 0:
                verdict, why = job_result.judge(job_result.read(result_file), job.require_output)
                detail = why
                if verdict == "DEFERRED":
                    status, reason = DEFERRED, why
                elif verdict == "FAILED":
                    status, reason = FAILED, why   # nothing produced: a retry in the same run cannot change that
                else:
                    status, reason = SUCCESS, None
                break
            if code == EXIT_KITE_SESSION:
                # Session study 2026-10-05: an invalid Kite token (logged in on the other machine) is one clear
                # reason, and a retry cannot fix it, so the job is not retried in this run (no Kite hammering).
                status, reason, failure_class = FAILED, KITE_SESSION_MESSAGE, retry_policy.LOGIN_NEEDED
                login_attempts += 1          # T-3568: a dead Kite login is not counted against the job
                local = self.clock().astimezone(IST)
                if (local.hour, local.minute) >= KITE_TOKEN_EXPIRY_IST and local.date() > session:
                    # T-978: a job caught up the next morning: the evening's token expired at 06:00 IST.
                    reason = (f"{KITE_SESSION_MESSAGE} (Kite tokens expire at about 06:00 IST, so this caught-up "
                              "job needs today's Kite login; it runs again as soon as you log in)")
                break
            if code in retry_policy.KILLED_EXIT_CODES:
                busy = self.heavy_probe()
                if busy:
                    # T-3407: killed by the container's memory cap while a backtest run computed beside it
                    status, failure_class = DEFERRED, retry_policy.HEAVY_BUSY
                    reason = (f"killed (exit {code}: the jobs container's memory cap) while {busy} computed beside it; "
                              "it runs again once that run has ended")
                    break
            status = TIMEOUT if code is None and reason and reason.startswith("timed out") else FAILED
            failure_class, permanent_why = retry_policy.classify(code, stderr_tail, job.config_error_exit_codes,
                                                                 job.depends_on)
            if failure_class == retry_policy.PERMANENT:
                break                          # T-930: a retry cannot fix it; not even the in-run retries
            if failure_class == retry_policy.DEPENDENCY_DOWN:
                # T-1659: wait for the service instead of spending the job's attempts on a service that is not there
                service = retry_policy.dependency_service(stderr_tail, job.depends_on)
                if (dependency_retries < self.MAX_DEPENDENCY_RETRIES
                        and self.wait_for_dependency(service, self.window_end(job, self.clock()))):
                    dependency_retries += 1
                    budget += 1                # this try is not counted against the job's own retries
                    waited = True
                    self.emit("batch_dependency_back", job=job.name, session=session.isoformat(), service=service)
                    continue
                break                          # still down: later passes try again while the window is open
        total = prior_attempts + attempts - login_attempts
        finished = self.clock()
        passes = passes_before + (1 if attempts else 0)
        retry = {"passes": passes, "round_session": round_session, "rounds": rounds}
        plain_reason, window_end, retry_at, retry_until = None, None, None, None
        if status in (FAILED, TIMEOUT) and failure_class == retry_policy.LOGIN_NEEDED:
            # T-1746: a dead Kite login: every later pass inside the job's window runs it again (no timer, no back-off
            # pass used); it stops (until the next session) only once that window is over.
            passes, window_end = passes_before, self.window_end(job, finished)
            retry_until = window_end.isoformat() if window_end else None
        elif status in (FAILED, TIMEOUT) and failure_class == retry_policy.DEPENDENCY_DOWN:
            # T-1659: not the job's fault: retried every dependency_retry_minutes while its window is open, without
            # using a back-off pass; once the window is missed the round stops (INCIDENT).
            plain_reason, passes = permanent_why, passes_before
            window_end = self.window_end(job, finished)
            retry_at = finished + timedelta(minutes=self.settings.dependency_retry_minutes)
            if window_end is None or retry_at >= window_end:
                retry_at = None
        elif status in (FAILED, TIMEOUT):
            retry_at = (None if failure_class == retry_policy.PERMANENT
                        else retry_policy.next_attempt(finished, passes, self.settings.retry_backoff_minutes))
        if status in (FAILED, TIMEOUT):
            error_line = retry_policy.last_error_line(stderr_tail) if code not in (None, 0) else None
            base = reason or status.lower()
            if error_line and error_line not in base:
                base = f"{base}: {error_line}"
            if plain_reason:
                base = f"{plain_reason} ({base})"
            reason = base
            retry.update(retry_status=retry_policy.stop_text(total, failure_class, permanent_why, retry_at, window_end),
                         failure_class=failure_class, next_attempt_at=retry_at.isoformat() if retry_at else None,
                         stopped=(window_end is None if failure_class == retry_policy.LOGIN_NEEDED
                                  else retry_at is None),
                         passes=passes, plain_reason=plain_reason, retry_until=retry_until)
            if retry_policy.gave_up({**retry, "rounds": rounds}):
                retry["retry_status"] = (f"gave up on this session after {rounds} rounds ({total} attempt(s) in this one); "
                                         "run it by hand with --force-session once the cause is fixed")
        elif status == DEFERRED and failure_class == retry_policy.HEAVY_BUSY:
            retry_at = finished + timedelta(minutes=self.settings.dependency_retry_minutes)
            retry.update(passes=passes_before, failure_class=failure_class, next_attempt_at=retry_at.isoformat(),
                         retry_status=retry_policy.heavy_busy_text(retry_at))
        elif status == DEFERRED:
            retry.update(passes=passes_before, failure_class=keep["failure_class"])
        return Outcome(job.name, session.isoformat(), status, total, code, reason,
                       started.isoformat(), finished.isoformat(), detail if status == SUCCESS else None, **retry)

    WAIT_RECHECKS = 5   # T-2098: a sleep may end a few ms before the wall clock reaches the time; sleep the rest

    def wait_for_step(self, job: Job, session: date, until: datetime, why: str | None) -> bool:
        """T-2063 / T-2098: sleep until a kept-later chain step's time (``not_before``) when it is at most
        ``chain_wait_max_minutes`` away, so the chain keeps its order and the step runs in this pass. True once the clock
        has reached ``until``; False for a longer (or unknown) wait, which is DEFERRED.
        Root cause of T-2098 (27/28 Oct): one sleep of the computed gap ended 12 ms before 16:05:00 on the wall clock
        (WSL2 clock sync), the strict re-check then DEFERRED the step, and the night rest stopped the stack before any
        later pass. The clock is re-read after every sleep and the remainder slept."""
        gap = (until - self.clock()).total_seconds()
        if gap > self.settings.chain_wait_max_minutes * 60:
            return False
        self.emit("batch_chain_wait", job=job.name, session=session.isoformat(), until=until.isoformat(), reason=why)
        for _ in range(self.WAIT_RECHECKS):
            remaining = (until - self.clock()).total_seconds()
            if remaining <= 0:
                return True
            self.sleep(remaining)
        return self.clock() >= until

    def _prune(self, state: dict, today: date) -> None:
        cutoff = (today - timedelta(days=self.settings.state_retention_days)).isoformat()
        for sessions in state["jobs"].values():
            for key in [k for k in sessions if k < cutoff]:
                del sessions[key]

    def run(self, *, only: set[str] | None = None, dry_run: bool = False,
            force_session: date | None = None, allow_market_hours: bool = False,
            cause: str | None = None) -> tuple[int, list[Outcome], list[tuple[str, str]]]:
        """Returns (exit code, outcomes, planned (job, session) pairs). ``cause``: why the scheduler started this pass
        (jobs.loop: slot / startup / retry job@session / login), logged with the plan (owner brief 10 Nov, P1)."""
        now = self.clock()
        try:
            with self.state.lock():
                state = self.state.load()
                skipped: list[dict] = []
                if force_session is not None:
                    planned = [(job, force_session) for job in self.settings.jobs if not only or job.name in only]
                else:
                    explained = self.planner.explain(now, state, only)
                    planned, skipped = explained["selected"], explained["skipped"]
                today = now.astimezone(IST).date()
                if not self.calendar.verified(today):
                    self.emit("batch_calendar_unverified", day=today.isoformat())
                pairs = [(job.name, day.isoformat()) for job, day in planned]
                if dry_run:
                    return EXIT_OK, [], pairs
                # P1 observability: why this pass runs, what it selected and what it left out (and why)
                self.emit("batch_plan", cause=cause or "manual", selected=[f"{j}@{d}" for j, d in pairs],
                          skipped=[f"{s['job']}@{s['session']}: {s['why']}" for s in skipped][:50],
                          forced=force_session is not None)
                if not planned:
                    self.emit("batch_no_work", cause=cause or "manual", skipped=len(skipped))
                outcomes = []
                advisory = advisory_jobs()
                attempted: set[tuple[str, date]] = set()
                queue = list(planned)
                while queue:
                    job, session = queue.pop(0)
                    attempted.add((job.name, session))
                    sessions = state["jobs"].setdefault(job.name, {})
                    due = self.due_sessions(job, self.clock()) if force_session is None else []
                    # code review 23 Oct #12: decided on the clock BEFORE the run, so a forced heavy job that starts
                    # in the window and ends after it (15:20 -> 15:50) is still logged as an override
                    override = (force_session is not None and allow_market_hours and job.kite_heavy
                                and self.in_live_window(self.clock()))
                    outcome = self._run_one(job, session, sessions.get(session.isoformat()),
                                            guard_live=force_session is None, latest_due=due[-1] if due else session,
                                            forced=force_session is not None,
                                            hold_heavy=force_session is not None and not allow_market_hours)
                    if override:
                        self.emit("batch_market_hours_override", job=job.name, session=session.isoformat())
                    stored = sessions.get(session.isoformat()) or {}
                    if not (force_session is not None and outcome.status == DEFERRED
                            and stored.get("status") == SUCCESS):
                        # Review 23 Oct: a forced run refused in market hours never replaces that session's SUCCESS
                        sessions[session.isoformat()] = {k: v for k, v in asdict(outcome).items()
                                                         if k not in ("job", "session")}
                    self._prune(state, today)
                    self.state.save(state)
                    outcomes.append(outcome)
                    self.emit("batch_job_result", job=job.name, session=outcome.session, status=outcome.status,
                              attempts=outcome.attempts, exit_code=outcome.exit_code, reason=outcome.reason,
                              failure_class=outcome.failure_class, next_attempt_at=outcome.next_attempt_at,
                              stopped=outcome.stopped, retry_status=outcome.retry_status,
                              duration_s=_seconds(outcome.started_at, outcome.finished_at))
                    if outcome.status == TIMEOUT or (outcome.reason or "").startswith(("stopped at", "heavy job stopped")):
                        # P1: a resource / time limit ended the job (its timeout, the live-window open, the night hold)
                        self.emit("batch_limit_hit", job=job.name, session=outcome.session, status=outcome.status,
                                  limit=f"timeout {job.timeout_seconds}s" if outcome.status == TIMEOUT else outcome.reason)
                    if outcome.status in (FAILED, TIMEOUT):
                        # T-216: a failed nightly job is an incident in the Operations collector, not just a
                        # journal line; the Batch page reads the same state (ideas/batch_health.py).
                        # T-1659: a service that was not running is a WARNING while the job can still run in its window
                        soft = job.name in advisory or (outcome.failure_class == retry_policy.DEPENDENCY_DOWN
                                                        and not outcome.stopped)
                        self.emit("batch_job_failed", severity="WARNING" if soft else "INCIDENT", advisory=soft,
                                  job=job.name, session=outcome.session,
                                  status=outcome.status, attempts=outcome.attempts, exit_code=outcome.exit_code,
                                  reason=outcome.reason, finished_at=outcome.finished_at,
                                  failure_class=outcome.failure_class, next_attempt_at=outcome.next_attempt_at,
                                  stopped=outcome.stopped, retry_status=outcome.retry_status,
                                  plain_reason=outcome.plain_reason)
                    if not queue and force_session is None:
                        # T-978: jobs that became due while this chain ran (each job once per pass), in plan order.
                        queue = [(j, d) for j, d in self.plan(self.clock(), state, only)
                                 if (j.name, d) not in attempted]
                        pairs += [(j.name, d.isoformat()) for j, d in queue]
        except LockBusy as exc:
            self.emit("batch_runner_busy", reason=str(exc), cause=cause or "manual")
            return EXIT_BUSY, [], []
        # An ADVISORY job's failure is a WARNING and does not mark the whole chain FAILED (exit 0).
        failed = [o for o in outcomes if o.status in (FAILED, TIMEOUT) and o.job not in advisory
                  and not (o.failure_class == retry_policy.DEPENDENCY_DOWN and not o.stopped)]
        self.emit("batch_pass_finished", cause=cause or "manual", jobs=len(outcomes), failed=len(failed),
                  duration_s=round((self.clock() - now).total_seconds(), 1))
        return (EXIT_FAILED if failed else EXIT_OK), outcomes, pairs

    def status(self) -> dict:
        state = self.state.load(quarantine=False)   # T-441 review: a read-only status never renames the state file
        today = self.clock().astimezone(IST).date()
        rows = {}
        for job in self.settings.jobs:
            sessions = state["jobs"].get(job.name, {})
            ok = sorted(d for d, r in sessions.items() if r.get("status") == SUCCESS)
            rows[job.name] = {"module": job.module, "last_success_session": ok[-1] if ok else None,
                              "recent": {d: sessions[d].get("status") for d in sorted(sessions)[-5:]},
                              "last_result": (sessions[ok[-1]].get("result") if ok else None),
                              "calendar_verified_today": self.calendar.verified(today)}
        return rows

