#!/usr/bin/env python3
"""The machine's night rest and morning start (T-2063, owner 26 Oct 2026). Runs on the Windows HOST, standard library only.

After the close the jobs container runs ONE after-close chain (core/config/batches.yaml); its last job writes a summary
(``chain/latest.json`` next to the scheduler state, in the jobs-state volume). A container cannot stop Docker, so the
host does it:

* the watchdog (deploy/docker/watchdog.py, every minute) calls ``rest_step``: once the summary of the newest closed
  session says ``done`` and lists no critical job that failed (T-2098; otherwise one ``rest_held`` row in the rest
  log says why and the stack stays up), it starts ``scripts\\mm.ps1 rest <session>`` once for that session (never inside the change
  freeze, never during a deploy, never for a session the owner already started the machine for, ops.conf
  CHAIN_REST_ENABLED=0 turns it off);
* T-3085: that rest waits while a backtest rebuild is really running (the rebuild's own state, an HTTP read of the
  ideas service's batch-health route through the web front door: ``read_rebuild``). The hard latest time comes from
  deploy/ops.conf: NIGHTLY_RUN_MINUTES before the next MORNING_START (``rest_latest``), the last moment the rest can still
  give the night's full suite its time. A rebuild that stopped writing progress reads as not running (killed);
* T-3443 (13 Nov 2026 07:59 IST: a chain that ended at 07:55 stopped the stack on a trading day): from that latest time
  on, and on a session day from MORNING_START to FREEZE_END, no rest starts at all (``rest_refusal``): a chain that
  ends that late only records done (one ``rest_skipped`` row) and the stack stays up;
* T-2344 (owner 29 Oct 2026: "why we need to run collector post 4PM after market?"): the collector rests earlier, on
  its own. ``collector_rest_step`` (the watchdog, every minute) starts ``scripts\\mm.ps1 rest-collector <session>``
  once, on a verified trading day after its close (today's session only, never inside the change freeze), when the
  collector's own end of day is done (the spool day's ``.compacted`` marker) and every job of the chain that reads its
  data (config/batches.yaml ``collector: true``) is SUCCESS for the session. Only the collector's project stops
  (Run-Docker.ps1 -Action feed-down, the command ``down`` runs first); the app stack still rests after the whole chain;
  the morning start brings both projects up again;
* ``rest`` writes the resting marker (the watchdog then stays quiet instead of reporting a stack it knows is down),
  stops the production stack (Run-Docker.ps1 -Action down: containers stop, volumes and images stay) and the local AI
  (Ollama on Windows; the ai container goes with the stack). T-3220 (owner 7 Nov 2026: "keep AI up for news"): when
  the rested session is followed by a day without a session (a weekend, a holiday; ``keep_ai_tonight``), the ai
  container (news collection and cleaning) and Ollama (its embeddings) keep running: the down names every other app
  service (Run-Docker.ps1 -Action down -Service ...) and the resting marker lists them as ``kept``; ops.conf
  REST_KEEP_AI_OFF_DAYS=0 turns it off;
* ``start`` (``scripts\\mm.ps1 start`` / ``morning``, the one command of the morning) starts Ollama and the stack as
  the desired-stack record says (T-2442: ``scripts\\mm.ps1 start-desired``, per service the commit deploy / rollback /
  hotfix last set, never a build; last-good.txt only while no record exists), waits until every service is healthy,
  runs the readiness checks (settings_overview --verify-live, the morning go/no-go), says what to do next (log in to
  Kite) and then WAITS for the login: once Kite is connected it waits for the contract facts (instrument list and warm-up, loaded by the services themselves), runs the
  go/no-go again and prints the backtest state. Jobs that need the login (LOGIN_NEEDED) run again on their own when the
  login changes (jobs.loop);
* T-3495 (owner 13 Nov 2026): ai and Ollama start only on use or for a short scheduled news run while the stack rests,
  and stop after an idle spell (``ai_demand_step``, run by the watchdog; ``ai-up`` / ``ai-down`` below);
* T-3804 (owner 17 Nov 2026): the WSL VM's size follows the part of the day (``do_vm_size``, opt-in per machine with
  MM_WSL_VM_SWITCH=1): the session size at the morning start, the night size at the night rest, both with the stack at
  rest; never inside the session window (``vm_size_step`` only alerts).

Never logs in to Kite, never reads or prints a secret, never places, modifies or cancels an order. Times come from the
one session schedule (core/shared/session.py through scripts/mm_policy.py): a non-trading day has no chain, so nothing
rests by itself on it.

    python deploy/docker/rest_cycle.py rest [--session YYYY-MM-DD]
    python deploy/docker/rest_cycle.py rest-collector [YYYY-MM-DD]
    python deploy/docker/rest_cycle.py start [--no-wait] [--login-wait-minutes N]
    python deploy/docker/rest_cycle.py ai-up [--by use|news]
    python deploy/docker/rest_cycle.py ai-down
    python deploy/docker/rest_cycle.py vm-size
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import shutil
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROD = json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]["prod"]
PROJECT, WEB = PROD["name"], PROD["url"].rstrip("/")
DATA_ROOT = ROOT / PROD["data_dir"]
STATE_DIR = DATA_ROOT / "watchdog"
RESTING_FILE, AWAKE_FILE, REST_LOG = "resting", "awake", "rest-log.jsonl"
JOBS_CONTAINER = f"{PROJECT}-jobs"
SERVICES = json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]
KEEP_AI_SERVICES = ("ai",)   # T-3220: what the rest before a day without a session keeps running (news + its embeddings)
TIER1 = tuple(s["name"] for s in SERVICES if s["tier"] == 1)
FEED = frozenset(s["name"] for s in SERVICES if s.get("project") == "feed")   # T-2123: the collector's own project
BATCHES = ROOT / "core" / "config" / "batches.yaml"
COMPOSE = ROOT / "deploy" / "docker" / "compose.yaml"
SPOOL_DIR, COMPACTED_MARKER = "spool", ".compacted"   # collector.spool day_dir / COMPACTED_MARKER (test-checked)
ORCH = f"{WEB}/api/ideas"
REBUILD_STATUS_URL = f"{WEB}/api/ideas/batch-health"   # T-3085: its backtest_version carries the rebuild's own progress
KITE_LOGIN_PAGE = f"{WEB}/system#kite"
KITE_ACCOUNTS_URL = f"{WEB}/api/broker/kite/accounts"   # T-3313: every registered Kite account's login state
OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_PROCESSES = ("ollama app.exe", "ollama.exe")   # the tray app and its server (Ollama for Windows)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FEED_PROJECT = f"{PROJECT}-feed"   # T-2123: the collector's own compose project (compose.feed.yaml)
START_GRACE_S = 20 * 60                 # T-2099: an attempt that has not brought every tier-1 service up by then failed
START_BACKOFF_S = (0, START_GRACE_S, 30 * 60, 60 * 60)   # the next try: after the grace, then 30 min, then hourly
# T-2442: the desired-stack record and the one deploy lock (deploy/docker/DesiredStack.ps1 writes both; read here)
SMOKE_DIR = ROOT / "local-data" / "deploy-smoke"
DESIRED_FILE, DESIRED_COLLECTOR_FILE, DEPLOY_LOCK = "desired.json", "desired-collector.json", "deploy.lock"
START_DESIRED = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "mm.ps1"),
                 "start-desired", "-FromStart"]
DEPLOY_LOCK_MAX_MINUTES = 120   # deploy/ops.conf DEPLOY_LOCK_MAX_MINUTES when unset: a lock held longer reads as stale
APP_SERVICES = tuple(s["name"] for s in SERVICES if s.get("project") != "feed")
START_ARGV = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "mm.ps1"),
              "start", "-NoWait"]
NIGHTLY = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "mm.ps1"), "nightly"]


def _load_policy():
    spec = importlib.util.spec_from_file_location("mm_policy_rest", ROOT / "scripts" / "mm_policy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


POLICY = _load_policy()


def summary_path(compose: Path = ROOT / "deploy" / "docker" / "compose.yaml") -> str:
    """The chain summary inside the jobs container: next to the scheduler state, whose one path is the compose anchor
    x-batch-state-file (jobs.chain.chain_dir: <state folder>/chain/latest.json)."""
    text = compose.read_text(encoding="utf-8")
    found = re.search(r"^x-batch-state-file:\s*&batch-state-file\s+(\S+)", text, re.M)
    if not found:
        raise ValueError("compose.yaml has no x-batch-state-file anchor")
    return found.group(1).rsplit("/", 1)[0] + "/chain/latest.json"


def state_path(compose: Path = COMPOSE) -> str:
    """The scheduler state (per job and session: status) inside the jobs container: the compose anchor x-batch-state-file."""
    found = re.search(r"^x-batch-state-file:\s*&batch-state-file\s+(\S+)", compose.read_text(encoding="utf-8"), re.M)
    if not found:
        raise ValueError("compose.yaml has no x-batch-state-file anchor")
    return found.group(1)


def compacted_marker_path(day: str, compose: Path = COMPOSE) -> str:
    """T-2344: the collector's end-of-day mark inside the jobs container: <MM_SIGNAL_DATA_DIR>/spool/<day>/.compacted
    (the jobs service mounts the collector's data volume at the same path; collector.service end_session writes it
    once the day's tick tape is compacted and verified)."""
    found = re.search(r"^\s+MM_SIGNAL_DATA_DIR:\s*(\S+)", compose.read_text(encoding="utf-8"), re.M)
    if not found:
        raise ValueError("compose.yaml sets no MM_SIGNAL_DATA_DIR for the jobs service")
    return f"{found.group(1).rstrip('/')}/{SPOOL_DIR}/{day}/{COMPACTED_MARKER}"


def collector_jobs(path: Path = BATCHES) -> tuple[str, ...]:
    """T-2344: the jobs flagged ``collector: true`` in config/batches.yaml (standard library only: the host has no
    YAML parser; tests compare it with jobs.jobs.parse_config)."""
    names, current = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        found = re.match(r"^\s*-\s+name:\s*(\S+)", line)
        if found:
            current = found.group(1)
        elif current and re.match(r"^\s+collector:\s*true\b", line):
            names.append(current)
    return tuple(names)


def conf_flag(conf: dict, key: str, default: bool) -> bool:
    raw = str(conf.get(key, "")).strip()
    return default if raw == "" else raw == "1"


# ── markers (host files under local-data/docker/watchdog) ───────────────────────────────────────────────────────────
def read_marker(state_dir: Path, name: str) -> dict | None:
    try:
        body = json.loads((state_dir / name).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def write_marker(state_dir: Path, name: str, body: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = state_dir / f"{name}.tmp"
    tmp.write_text(json.dumps(body), encoding="utf-8")
    os.replace(tmp, state_dir / name)


def clear_marker(state_dir: Path, name: str) -> None:
    try:
        (state_dir / name).unlink()
    except FileNotFoundError:
        pass


def log_row(state_dir: Path, row: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / REST_LOG).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def _parse_at(raw) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def outcome_row(state_dir: Path, event: str, session: str, since: datetime) -> dict | None:
    """The newest ``event`` row of ``session`` in the rest log written at or after ``since`` (the launch): the outcome
    of that launch, or None while it still runs (or wrote nothing)."""
    try:
        lines = (state_dir / REST_LOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("event") != event or row.get("session") != session:
            continue
        at = _parse_at(row.get("at"))
        if at is not None and at >= since:
            return row
    return None


# T-2625 (30 Oct 2026, 16:25 IST): the collector's rest waited 30 min on the machine-wide Run-Docker lock that the
# 16:10 after-close copy held for 47 min, gave up ("was not started in parallel") and, because the watchdog had marked
# the session as rested before the launch, was never tried again: the collector ran until the whole stack rested at
# 18:11. A launch whose outcome row says it failed or was refused is now tried again on a later watchdog pass.
REST_RETRY_S = 5 * 60        # a failed / refused stop is tried again this long after its outcome row
REST_MAX_ATTEMPTS = 6        # per session; then one *_gave_up row (the full rest still stops everything at night)


def retry_failed_launch(rest: dict, *, mark: str, kind: str, event: str, state_dir: Path, when: datetime,
                        dry_run: bool) -> str:
    """T-2625: when the launch recorded under ``rest[mark]`` (the session) ended with a failed or refused stop (its
    rest-log ``event`` row has a docker_down_exit other than 0), clear the mark once REST_RETRY_S passed so this pass
    decides again (and launches again), up to REST_MAX_ATTEMPTS per session. Mutates ``rest``; returns what it did
    ('' = nothing: no launch, still running, or it succeeded)."""
    session, launched = rest.get(mark), _parse_at(rest.get(f"{kind}_launched_at"))
    if not session or launched is None:
        return ""
    row = outcome_row(state_dir, event, session, launched)
    if row is None or row.get("docker_down_exit") == 0:
        return ""
    failed_at = _parse_at(row.get("at")) or launched
    if (when - failed_at).total_seconds() < REST_RETRY_S:
        return f"the last {event} of {session} failed; it is tried again {REST_RETRY_S // 60} min after it"
    attempts = rest.get(f"{kind}_attempts") or {}
    n = int(attempts.get("n") or 1) if attempts.get("session") == session else 1
    why = (row.get("detail") or row.get("refused") or f"exit {row.get('docker_down_exit')}")[:200]
    if dry_run:
        return f"the {event} of {session} failed ({why}): it would be tried again"
    rest.pop(f"{kind}_launched_at", None)
    if n >= REST_MAX_ATTEMPTS:
        log_row(state_dir, {"at": when.isoformat(), "event": f"{event}_gave_up", "session": session, "attempts": n,
                            "reason": why})
        return f"the {event} of {session} failed {n} times: not tried again"
    rest.pop(mark, None)
    log_row(state_dir, {"at": when.isoformat(), "event": f"{event}_retry", "session": session, "attempt": n + 1,
                        "reason": why})
    return f"the {event} of {session} failed ({why}): trying again (attempt {n + 1})"


def confirm_collector_rest(rest: dict, *, state_dir: Path, dry_run: bool) -> str:
    """T-3538 (review 14 Nov 2026): ``collector_rested_session`` is the rest REQUESTED (written before the launch, so a
    launch is never repeated); the collector readers (core/shared/collector_state.py) skip the collector only once the
    stop is CONFIRMED: the launch's own ``collector_rest`` rest-log row with ``docker_down_exit`` 0. Records
    ``collector_rest_confirmed`` (the session) and its time in ``rest``; returns the session it confirmed now, else ''.
    A failed or refused stop never confirms (retry_failed_launch tries it again)."""
    session, launched = rest.get("collector_rested_session"), _parse_at(rest.get("collector_launched_at"))
    if not session or launched is None or rest.get("collector_rest_confirmed") == session:
        return ""
    row = outcome_row(state_dir, "collector_rest", session, launched)
    if row is None or row.get("docker_down_exit") != 0 or dry_run:
        return ""
    rest["collector_rest_confirmed"] = session
    rest["collector_rest_confirmed_at"] = row.get("at")
    return session


def _note_launch(rest: dict, *, kind: str, session: str, when: datetime) -> None:
    attempts = rest.get(f"{kind}_attempts") or {}
    n = int(attempts.get("n") or 0) if attempts.get("session") == session else 0
    rest[f"{kind}_attempts"] = {"session": session, "n": n + 1}
    rest[f"{kind}_launched_at"] = when.isoformat()


# ── the session rule (core/shared/session.py through scripts/mm_policy.py) ──────────────────────────────────────────
def newest_closed_session(now: datetime, schedule, ms=None) -> date | None:
    """The newest session whose F&O close has passed at ``now``: today after its close, else the session before.
    A verified holiday or weekend is never one; None when the schedule cannot be read (nothing rests on a guess)."""
    ms = ms or POLICY.session_module()
    if schedule is None or ms is None:
        return None
    local = now.astimezone(ms.IST)
    today = local.date()
    if schedule.is_trading_day(today) is True:
        fo = schedule.window(today, "FO")
        if fo is not None and local.time().replace(tzinfo=None) >= fo[1]:
            return today
    day = ms.previous_session(today, schedule=schedule)
    return day if schedule.is_trading_day(day) is True else None


def rest_decision(summary: dict | None, *, session: date | None, rested: str | None,
                  awake: str | None, enabled: bool, freeze_held: bool, maintenance: bool,
                  jobs_state: dict | None = None) -> dict:
    """Pure: may the host stop the stack for the night now? {"action": "rest"|"none", "reason", "session"}.
    ``jobs_state``: the scheduler state's ``jobs`` (read_state_jobs), so a held rest names the job and its state."""
    def no(why: str) -> dict:
        return {"action": "none", "reason": why, "session": session.isoformat() if session else None}
    if not enabled:
        return no("automatic rest is off (deploy/ops.conf CHAIN_REST_ENABLED=0)")
    if session is None:
        return no("no closed trading session (or the session schedule is unreadable)")
    key = session.isoformat()
    if rested and rested >= key:
        return no(f"already rested after the chain of {key}")
    if awake and awake >= key:
        return no(f"the owner started the machine after the chain of {key} (mm start): it stays up")
    if freeze_held:
        return no("inside the change freeze: the stack keeps running")
    if maintenance:
        return no("a deploy is running (maintenance flag)")
    progress = chain_progress(jobs_state, key)   # T-3784: which job holds it, in which state
    if not summary:
        return no("no chain summary yet" + (f"; {progress}" if progress else ""))
    if summary.get("session") != key:
        return no(f"the chain of {key} has not finished (newest summary: {summary.get('session')})"
                  + (f"; {progress}" if progress else ""))
    if not summary.get("done"):
        waiting = (summary.get("waiting") or []) + (summary.get("retrying") or [])
        out = no(f"the chain of {key} is still running"
                 + (f" (still to run: {', '.join(waiting)})" if waiting else "") + (f"; {progress}" if progress else ""))
        stuck = stuck_jobs(summary)
        return {**out, "stuck": stuck} if stuck else out
    # T-2098: the stack rests only when every critical job (config/batches.yaml critical: true) succeeded
    if "critical_not_ok" not in summary:
        return no(f"the chain summary of {key} does not say whether the critical jobs succeeded: the stack stays up")
    bad = summary.get("critical_not_ok") or []
    if bad:
        return {**no(f"the after-close chain of {key} ended, but " + "; ".join(
            f"{b.get('job')} did not succeed ({str(b.get('status') or 'not run').lower()}"
            + (f": {b['reason']}" if b.get("reason") else "") + ")" for b in bad)
            + ": the stack stays up so it can run again"), "stuck": stuck_jobs(summary)}
    return {"action": "rest", "session": key,
            "reason": f"the after-close chain of {key} is done ({summary.get('verdict')}): stopping the stack for the night"}


# T-3304 (6-12 Nov 2026: the rest was held every night by capture_recover DEFERRED, so the nightly suite never ran): a job
# that waits (DEFERRED / SKIPPED) or failed with no retry left holds the rest only for REST_HOLD_MAX_MINUTES (deploy/ops.conf),
# counted from the first watchdog run that saw the hold; then the rest goes ahead with one incident row naming the jobs.
# A job still to run (not run yet) or with a retry pending holds as before.
REST_HOLD_MAX_MINUTES = 120   # deploy/ops.conf REST_HOLD_MAX_MINUTES when unset or not a number


def hold_max_minutes(conf: dict) -> int:
    try:
        value = int(str(conf.get("REST_HOLD_MAX_MINUTES") or "").strip())
    except ValueError:
        return REST_HOLD_MAX_MINUTES
    return value if value > 0 else REST_HOLD_MAX_MINUTES


def stuck_jobs(summary: dict) -> list[str]:
    """Pure: the jobs of a chain summary that hold the rest with nothing left to come: waiting (DEFERRED / SKIPPED) or
    critical and not succeeded with no retry pending. [] while any job is still to run or has a retry pending (the chain
    is really still running) or the summary does not say (an older summary without counts)."""
    counts = summary.get("counts")
    if not isinstance(counts, dict) or counts.get("not_run") != 0 or summary.get("retrying"):
        return []
    names = list(summary.get("waiting") or [])
    names += [b.get("job") for b in summary.get("critical_not_ok") or [] if b.get("job") not in names]
    return [str(n) for n in names if n]


def _ist_clock(raw) -> str:
    at = _parse_at(raw)
    ms = POLICY.session_module()
    if at is None or ms is None:
        return str(raw)
    return f"{at.astimezone(ms.IST):%H:%M} IST"


def chain_progress(jobs_state: dict | None, key: str) -> str:
    """Pure (T-3784, 16 Nov 2026: the rest log said only "the chain of 2026-11-16 has not finished (newest summary:
    2026-11-13)" for two hours while test_day_run waited for a retry): the session's jobs that have a result other than
    success, each with its state, its retry and its reason; '' when the state was not read."""
    if not isinstance(jobs_state, dict):
        return ""
    other = []   # no success count: the rest log writes one row per new reason, not one per finished job
    for name, per_session in jobs_state.items():
        record = per_session.get(key) if isinstance(per_session, dict) else None
        if not isinstance(record, dict):
            continue
        status = str(record.get("status") or "").upper()
        if status == "SUCCESS":
            continue
        text = f"{name} {status.lower() or 'started'}"
        if _record_retrying(record):
            text += (f", tried again at about {_ist_clock(record['next_attempt_at'])}" if record.get("next_attempt_at")
                     else f", tried again until about {_ist_clock(record.get('retry_until'))}")
        elif status in ("FAILED", "TIMEOUT"):
            text += ", no retry left"
        if record.get("reason"):
            text += f" ({str(record['reason'])[:160]})"
        other.append(text)
    return f"not succeeded so far: {'; '.join(other)}" if other else ""


def _record_retrying(record: dict) -> bool:
    """A failed job the runner still tries again for this session: the same rule as core/jobs/chain.py _retrying (the
    host reads the scheduler state with the standard library only; tests compare the two)."""
    return (record.get("status") in ("FAILED", "TIMEOUT") and not record.get("stopped")
            and bool(record.get("next_attempt_at") or record.get("retry_until")))


def bounded_hold(rest: dict, key: str, *, session: str, stuck: list[str], when: datetime, max_minutes: int,
                 dry_run: bool) -> dict | None:
    """T-3304: the clock of a hold by stuck jobs, kept in the watchdog state under ``rest[key]``
    ({session, since, jobs}). Returns None while the wait runs, or once it is over {"jobs", "minutes", "since"}. A hold
    of another kind (or another session) clears the clock. Mutates ``rest`` unless ``dry_run``."""
    held = rest.get(key) if isinstance(rest.get(key), dict) else None
    if not stuck:
        if held and not dry_run:
            rest.pop(key, None)
        return None
    since = _parse_at((held or {}).get("since")) if (held or {}).get("session") == session else None
    if since is None:
        since = when
        if not dry_run:
            rest[key] = {"session": session, "since": when.isoformat(), "jobs": stuck}
    waited = (when - since).total_seconds() / 60
    if waited < max_minutes:
        return None
    return {"jobs": stuck, "minutes": int(waited), "since": since.isoformat()}


def read_summary(docker, path: str | None = None) -> dict | None:
    """The chain summary from the jobs container (read-only `docker exec cat`; the file holds no secret)."""
    try:
        out = docker("exec", JOBS_CONTAINER, "cat", path or summary_path(), timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        body = json.loads(out.stdout)
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def rebuild_status(code: int | None, body: object) -> dict:
    """Pure (T-3085): the answer of the batch-health route as {"state": "running"|"none"|"unknown", "line"}. ``rebuild``
    in its ``backtest_version`` is backtest.core.stale_check.rebuild_progress: the rebuild's own progress file, None once
    it finished, failed, or stopped writing (killed). ``line`` stays the same minute to minute (one rest-log row)."""
    def unknown(why: str) -> dict:
        return {"state": "unknown", "line": f"the backtest rebuild state could not be read ({why})"}
    if code != 200 or not isinstance(body, dict):
        return unknown(f"batch-health answered {code}")
    version = body.get("backtest_version")
    if not isinstance(version, dict) or not version.get("version_state"):
        return unknown("batch-health has no backtest version state")
    if version["version_state"] == "CURRENT":
        return {"state": "none", "line": ""}
    rebuild = version.get("rebuild")
    if not isinstance(rebuild, dict):
        return {"state": "none", "line": ""}
    if rebuild.get("state") == "RUNNING":
        return {"state": "running", "line": f"a backtest rebuild is running (started {rebuild.get('started_at')})"}
    return unknown(f"its progress file: {rebuild.get('error') or rebuild.get('state')}")


def read_rebuild(http=None) -> dict:
    """T-3085: the host's read of the rebuild state from outside the jobs container: GET batch-health on the web front
    door (read-only, the same answer System shows)."""
    return rebuild_status(*(http or Host().http)(REBUILD_STATUS_URL, 15))


def rest_latest(now: datetime, conf: dict, schedule) -> datetime | None:
    """T-3085: the rest waits for a rebuild until this time at the latest: NIGHTLY_RUN_MINUTES before the next
    MORNING_START (deploy/ops.conf). None when NIGHTLY_RUN_MINUTES is not a number or no morning start is found: then
    the rest does not wait."""
    try:
        run = int(conf.get("NIGHTLY_RUN_MINUTES") or "")
    except ValueError:
        return None
    found = next_morning_start(now, conf, schedule) if run > 0 else None
    return found[2] - timedelta(minutes=run) if found else None


def rebuild_wait(status: dict, *, latest: datetime | None) -> dict:
    """Pure (T-3085): should the rest wait for this rebuild state? A state that cannot be read waits too (one failed read
    must not kill a rebuild), up to the same latest time; past it no rest starts at all (T-3443, ``rest_refusal``).
    {"wait": bool, "line": what the rest log says}."""
    if status["state"] == "none":
        return {"wait": False, "line": ""}
    if latest is None:
        return {"wait": False, "line": f"{status['line']}, but deploy/ops.conf gives no latest time (MORNING_START, "
                                       "NIGHTLY_RUN_MINUTES): the rest goes ahead"}
    clock = f"{latest.astimezone(POLICY.session_module().IST):%a %d %b %H:%M} IST"
    return {"wait": True, "line": f"{status['line']}: the rest waits until it ends, at the latest until {clock}"}


def trading_day_hold(now: datetime, conf: dict, schedule) -> dict:
    """The trading day itself at ``now``: the one hold rule (``POLICY.hold_at``) over ops.conf MORNING_START to
    FREEZE_END, the window in which the watchdog starts a stack that is not up. ``held`` = inside it."""
    return POLICY.hold_at(now, conf.get("MORNING_START") or None, conf.get("FREEZE_END") or None, conf, schedule=schedule)


def rest_refusal(now: datetime, conf: dict, schedule) -> str | None:
    """T-3443 (13 Nov 2026 07:59 IST: the chain of 12 Nov ended at 07:55 after a backtest rebuild and the rest took the
    whole stack down one minute before the morning start of a trading day): why no automatic rest may START at ``now``,
    None when it may. Two answers of the existing rules, no clock rule of its own:

    * the trading day itself: a session day from MORNING_START to FREEZE_END (the one hold rule, ``POLICY.hold_at``,
      the window the morning start and the nightly suite use);
    * the end of the night: from ``rest_latest`` (NIGHTLY_RUN_MINUTES before the next MORNING_START, counted from
      ``now``; without NIGHTLY_RUN_MINUTES the next MORNING_START itself) on. A chain that ends later only records done.
    """
    today = trading_day_hold(now, conf, schedule)
    if today.get("day") is None:
        return "the session schedule (core/shared/session.py) is missing: no automatic rest"
    if today["held"]:
        return (f"inside the trading day of {today['day']} ({today['start']}-{today['end']} IST, MORNING_START to "
                "FREEZE_END): no rest")
    found = next_morning_start(now, conf, schedule, today)
    if found is None:
        return None
    day, clock, begins = found
    latest = rest_latest(now, conf, schedule) or begins
    if now >= latest:
        at = latest.astimezone(POLICY.session_module().IST)
        # no minute count in the line: the rest log gets one row per new reason, not one per watchdog minute
        return (f"too late for a night rest: the night's last rest time was {at:%H:%M} IST (deploy/ops.conf "
                f"NIGHTLY_RUN_MINUTES before the next morning start, {day.isoformat()} {clock} IST): the stack stays up")
    return None


def rest_step(state: dict, new_state: dict, conf: dict, now: float, *, dry_run: bool, maintenance: bool,
              freeze_held: bool, schedule, docker, launch, state_dir: Path = STATE_DIR, rebuild=None) -> dict:
    """The watchdog's part (every run): start ``mm rest <session>`` once when the newest closed session's chain is
    done. The summary is read only when a rest could follow (cheap checks first). ``launch(argv)`` starts the rest in
    the background; the session is recorded in the watchdog state before it, so it starts at most once. ``rebuild()``:
    the state of a backtest rebuild (read_rebuild, only when a rest would follow; T-3085: the rest waits for it)."""
    rest = dict(state.get("rest") or {})
    when = datetime.fromtimestamp(now, timezone.utc)
    retry = retry_failed_launch(rest, mark="rested_session", kind="rest", event="rest", state_dir=state_dir, when=when,
                                dry_run=dry_run)
    session = newest_closed_session(when, schedule)
    awake = (read_marker(state_dir, AWAKE_FILE) or {}).get("session")
    pre = rest_decision({"session": session.isoformat() if session else None, "done": True, "critical_not_ok": []},
                        session=session, rested=rest.get("rested_session"), awake=awake,
                        enabled=conf_flag(conf, "CHAIN_REST_ENABLED", True), freeze_held=freeze_held,
                        maintenance=maintenance)
    if pre["action"] != "rest":
        new_state["rest"] = rest
        return {**pre, "retry": retry} if retry else pre
    summary = read_summary(docker)
    # T-3784: a chain that has not ended reads the scheduler state too, so the held line names the job and its state
    unfinished = not summary or summary.get("session") != session.isoformat() or not summary.get("done")
    decision = rest_decision(summary, session=session,
                             rested=rest.get("rested_session"), awake=awake, enabled=True, freeze_held=freeze_held,
                             maintenance=maintenance, jobs_state=read_state_jobs(docker) if unfinished else None)
    over = bounded_hold(rest, "stuck_hold", session=decision["session"], stuck=decision.get("stuck") or [], when=when,
                        max_minutes=hold_max_minutes(conf), dry_run=dry_run)
    if over:   # T-3304: the stuck jobs held the rest for REST_HOLD_MAX_MINUTES: it goes ahead, with one incident row
        names = ", ".join(over["jobs"])
        line = (f"the after-close chain of {decision['session']} held the night rest for {over['minutes']} min on "
                f"{names} (waiting or failed with no retry left): the rest goes ahead (deploy/ops.conf REST_HOLD_MAX_MINUTES)")
        decision = {"action": "rest", "session": decision["session"], "reason": line}
    elif decision.get("stuck"):
        decision["reason"] += (f"; nothing of it is left to run: the rest waits at most {hold_max_minutes(conf)} min "
                               "(deploy/ops.conf REST_HOLD_MAX_MINUTES)")
    late = rest_refusal(when, conf, schedule) if decision["action"] == "rest" else None
    if late:   # T-3443: a chain that ends after the night's last rest time only records done; nothing stops
        decision = {"action": "none", "session": decision["session"], "late": True,
                    "reason": f"the after-close chain of {decision['session']} is done, but {late}"}
        if not dry_run:
            rest.pop("rebuild_wait", None)
    if decision["action"] == "rest" and rebuild is not None:
        wait = rebuild_wait(rebuild(), latest=rest_latest(when, conf, schedule))
        if wait["wait"]:
            decision = {"action": "none", "reason": wait["line"], "session": decision["session"]}
            if not dry_run:
                rest["rebuild_wait"] = True
        elif not dry_run:
            if wait["line"]:
                log_row(state_dir, {"at": when.isoformat(), "event": "rest_wait_over", "session": decision["session"],
                                    "reason": wait["line"]})
            elif rest.get("rebuild_wait"):
                log_row(state_dir, {"at": when.isoformat(), "event": "rest_wait_ended", "session": decision["session"],
                                    "reason": "the backtest rebuild is no longer running: the rest goes ahead"})
            rest.pop("rebuild_wait", None)
    if retry:
        decision["retry"] = retry
    if decision["action"] == "rest" and over:   # the one incident row (watchdog.py writes it) and one rest-log row
        decision["incident"] = {"service": "after-close-chain", "action": "report", "reason": line}
        if not dry_run:
            log_row(state_dir, {"at": when.isoformat(), "event": "rest_hold_over", "session": decision["session"],
                                "jobs": over["jobs"], "since": over["since"], "reason": line})
    if decision["action"] == "rest" and not dry_run:
        rest.pop("stuck_hold", None)
        rest["rested_session"] = decision["session"]
        _note_launch(rest, kind="rest", session=decision["session"], when=when)
        new_state["rest"] = rest
        launch(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "mm.ps1"),
                "rest", decision["session"]])
        decision["result"] = "rest started"
    else:
        if decision["action"] != "rest" and not dry_run and rest.get("blocked") != decision["reason"]:
            # T-2098: one plain line in the rest log per new reason the stack stays up (not one per watchdog minute)
            rest["blocked"] = decision["reason"]
            log_row(state_dir, {"at": when.isoformat(), "event": "rest_skipped" if decision.get("late") else "rest_held",
                                "session": decision["session"], "reason": decision["reason"]})
        new_state["rest"] = rest
    return decision


def collector_rest_decision(jobs_state: dict | None, compacted: bool | None, *, session: date | None, today: date,
                            collector_rested: str | None, rested: str | None, awake: str | None, enabled: bool,
                            freeze_held: bool, maintenance: bool, jobs: tuple[str, ...]) -> dict:
    """Pure (T-2344): may the host stop the collector now, before the rest of the chain ends?
    ``jobs_state``: the scheduler state's ``jobs`` ({job: {session: {status}}}); ``compacted``: the collector's
    end-of-day mark of the session exists (None = could not be read). {"action": "rest-collector"|"none", ...}."""
    def no(why: str) -> dict:
        return {"action": "none", "reason": why, "session": session.isoformat() if session else None}
    if not enabled:
        return no("automatic rest is off (deploy/ops.conf CHAIN_REST_ENABLED=0)")
    if session is None:
        return no("no closed trading session (or the session schedule is unreadable)")
    key = session.isoformat()
    if session != today:   # only right after today's close: never a morning stop for yesterday's session
        return no(f"the newest closed session {key} is not today: the collector stays as it is")
    if collector_rested and collector_rested >= key:
        return no(f"the collector already rested after its work of {key}")
    if rested and rested >= key:
        return no(f"the whole stack rested after the chain of {key}")
    if awake and awake >= key:
        return no(f"the owner started the machine after the close of {key} (mm start): it stays up")
    if freeze_held:
        return no("inside the change freeze: the collector keeps running")
    if maintenance:
        return no("a deploy is running (maintenance flag)")
    if not jobs:
        return no("config/batches.yaml flags no collector job: the collector rests with the stack")
    if jobs_state is None:
        return no("the scheduler state could not be read: the collector stays up")
    if compacted is not True:
        return no(f"the collector's end of day of {key} is not done yet (tick tape not compacted)")
    waiting, stuck = [], []
    for name in jobs:
        record = ((jobs_state.get(name) or {}).get(key)) or {}
        status = record.get("status")
        if status != "SUCCESS":
            # T-3784: no record = the chain has not reached it yet (it starts after_close_minutes after the close; the
            # 16 Nov line "live_reconcile (not run)" at 15:45 IST read like a job that was skipped)
            waiting.append(f"{name} ({str(status).lower() if status else 'not started yet'})")
            # T-3304: waiting (DEFERRED / SKIPPED) or failed with no retry left: nothing more comes by itself
            if status in ("DEFERRED", "SKIPPED") or (status in ("FAILED", "TIMEOUT") and not _record_retrying(record)):
                stuck.append(name)
    if waiting:
        out = no(f"collector jobs of {key} not yet succeeded: {', '.join(waiting)}")
        return {**out, "stuck": stuck} if len(stuck) == len(waiting) else out
    return {"action": "rest-collector", "session": key,
            "reason": f"the collector's work of {key} is done ({', '.join(jobs)} succeeded, tick tape compacted): "
                      "stopping the collector; the app stack rests after the whole chain"}


def read_state_jobs(docker, path: str | None = None) -> dict | None:
    """The scheduler state's per-job results from the jobs container (read-only `docker exec cat`; no secret in it)."""
    try:
        out = docker("exec", JOBS_CONTAINER, "cat", path or state_path(), timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        body = json.loads(out.stdout)
    except ValueError:
        return None
    jobs = body.get("jobs") if isinstance(body, dict) else None
    return jobs if isinstance(jobs, dict) else None


def read_compacted(docker, day: str) -> bool | None:
    """True when the collector's end-of-day mark of ``day`` exists (read-only `docker exec test -f`)."""
    try:
        out = docker("exec", JOBS_CONTAINER, "test", "-f", compacted_marker_path(day), timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.returncode == 0


def collector_rest_step(state: dict, new_state: dict, conf: dict, now: float, *, dry_run: bool, maintenance: bool,
                        freeze_held: bool, schedule, docker, launch, state_dir: Path = STATE_DIR,
                        jobs: tuple[str, ...] | None = None) -> dict:
    """The watchdog's part (every run, after ``rest_step``): start ``mm rest-collector <session>`` once when the
    collector's own after-close work is done. Cheap checks first; the container is read only when a rest could follow.
    The session is recorded in the watchdog state before the launch, so it starts at most once; that record is the rest
    REQUESTED, and ``collector_rest_confirmed`` follows on a later pass once the stop succeeded (T-3538)."""
    rest = dict(new_state.get("rest") or state.get("rest") or {})
    when = datetime.fromtimestamp(now, timezone.utc)
    retry = retry_failed_launch(rest, mark="collector_rested_session", kind="collector", event="collector_rest",
                                state_dir=state_dir, when=when, dry_run=dry_run)
    confirm_collector_rest(rest, state_dir=state_dir, dry_run=dry_run)   # T-3538: requested -> confirmed stop
    session = newest_closed_session(when, schedule)
    ms = POLICY.session_module()
    today = when.astimezone(ms.IST).date() if ms is not None else when.date()
    awake = (read_marker(state_dir, AWAKE_FILE) or {}).get("session")
    jobs = collector_jobs() if jobs is None else jobs
    args = dict(session=session, today=today, collector_rested=rest.get("collector_rested_session"),
                rested=rest.get("rested_session"), awake=awake, enabled=conf_flag(conf, "CHAIN_REST_ENABLED", True),
                freeze_held=freeze_held, maintenance=maintenance, jobs=jobs)
    assumed_done = {j: {session.isoformat(): {"status": "SUCCESS"}} for j in jobs} if session else {}
    pre = collector_rest_decision(assumed_done, True, **args)
    if pre["action"] != "rest-collector":
        new_state["rest"] = rest
        return {**pre, "retry": retry} if retry else pre
    decision = collector_rest_decision(read_state_jobs(docker), read_compacted(docker, session.isoformat()), **args)
    # T-3304: the collector rests only after its own jobs succeeded, or after REST_HOLD_MAX_MINUTES on jobs that wait
    # or failed with no retry left (tick tape compacted), with one incident row naming them
    over = bounded_hold(rest, "collector_stuck_hold", session=session.isoformat(), stuck=decision.get("stuck") or [],
                        when=when, max_minutes=hold_max_minutes(conf), dry_run=dry_run)
    if over:
        line = (f"collector jobs of {session.isoformat()} held the collector's rest for {over['minutes']} min on "
                f"{', '.join(over['jobs'])} (waiting or failed with no retry left; tick tape compacted): the collector "
                "rests (deploy/ops.conf REST_HOLD_MAX_MINUTES)")
        decision = {"action": "rest-collector", "session": session.isoformat(), "reason": line,
                    "incident": {"service": "collector-rest", "action": "report", "reason": line}}
        if not dry_run:
            log_row(state_dir, {"at": when.isoformat(), "event": "collector_rest_hold_over", "session": decision["session"],
                                "jobs": over["jobs"], "since": over["since"], "reason": line})
            rest.pop("collector_stuck_hold", None)
    elif decision.get("stuck"):
        decision["reason"] += (f"; nothing of them is left to run: the collector waits at most {hold_max_minutes(conf)} "
                               "min (deploy/ops.conf REST_HOLD_MAX_MINUTES)")
    if retry:
        decision["retry"] = retry
    if decision["action"] == "rest-collector" and not dry_run:
        rest["collector_rested_session"] = decision["session"]
        _note_launch(rest, kind="collector", session=decision["session"], when=when)
        new_state["rest"] = rest
        launch(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "mm.ps1"),
                "rest-collector", decision["session"]])
        decision["result"] = "collector rest started"
        return decision
    if decision["action"] != "rest-collector" and not dry_run and rest.get("collector_blocked") != decision["reason"]:
        rest["collector_blocked"] = decision["reason"]   # one rest-log line per new reason, not one per minute
        log_row(state_dir, {"at": when.isoformat(), "event": "collector_rest_held", "session": decision["session"],
                            "reason": decision["reason"]})
    new_state["rest"] = rest
    return decision


def start_decision(now: datetime, *, window: dict | None, rested: str | None, stack_up: bool, maintenance: bool,
                   attempts: list[float], deploying: str = "") -> dict:
    """Pure (T-2099, owner 29 Oct 2026: "start AUTOMATICALLY in the morning; the owner's only step is the Kite login"):
    may the watchdog start the stack now? ``window``: the day's answer of the one hold rule over ops.conf
    MORNING_START (day_window: session, verified, start). From that time on a session day, until the night rest of the
    day's chain, a stack that is not up is started (also on the first run after a PC restart); an unverified day starts
    anyway (starting is safe) and says so. Never inside a deploy. ``attempts``: today's start times (epoch s): a start
    that did not bring the stack up is tried again after START_BACKOFF_S. {"action": "start"|"none", "reason", "note"}."""
    def no(why: str) -> dict:
        return {"action": "none", "reason": why}
    if window is None:
        return no("the session schedule could not be read")
    day = window.get("day")
    if not window.get("session"):
        return no(f"{day} is not a trading day ({window.get('state')})")
    if not window.get("start"):
        return no(f"no morning start time for {day} (deploy/ops.conf MORNING_START)")
    clock = window.get("clock") or ""
    if clock < window["start"]:
        return no(f"before the morning start {window['start']} IST")
    if rested and rested >= day:
        return no(f"rested after the after-close chain of {day}: it starts again on the next session morning")
    if maintenance:
        return no("a deploy is running (maintenance flag)")
    if deploying:   # T-2442: a deploy / rollback / hotfix holds the deploy lock, also after its compose up ended
        return no(f"a deploy holds the deploy lock ({deploying})")
    if stack_up:
        return no("the stack is up")
    ts = now.timestamp()
    if attempts:   # back-off: never before the last attempt had its grace, then 30 / 60 min apart
        n = len(attempts)
        wait = max(START_GRACE_S, START_BACKOFF_S[min(n, len(START_BACKOFF_S) - 1)])
        if ts - attempts[-1] < wait:
            return no(f"start attempt {n} is still being given its time (the next try {wait // 60} min after it)")
    note = "" if window.get("verified", True) else "the calendar does not verify today: starting anyway (starting is safe)"
    return {"action": "start", "reason": f"session day {day}, after the morning start {window['start']} IST, stack not up"
            + (f" (attempt {len(attempts) + 1})" if attempts else ""), "note": note}


def start_step(state: dict, new_state: dict, now: float, *, window: dict | None, rested: str | None,
               rows: list[dict], maintenance: bool, dry_run: bool, launch, state_dir: Path = STATE_DIR,
               collector_rested: str | None = None, deploying: str = "", ai_on: bool | None = None,
               ollama_up=None, ai_app=None, engine_down: bool = False, crashed_feed: bool = False) -> dict:
    """The watchdog's part of the morning start (every run, also while resting). Idempotent: one start per attempt
    slot, recorded in the watchdog state before the launch; one rest-log line per start and per failed attempt.
    Returns the decision plus ``actions``: a failed attempt reports each missing tier-1 service as a container incident
    (the T-2126 service-down alert). ``engine_down``: the watchdog could not reach the Docker engine this run (11 Nov
    2026): the start and failure rows say so (``mm start`` then starts Docker Desktop first, ensure_engine).
    ``crashed_feed`` (T-3484): inside the change freeze the collector stopped while Docker ran (watchdog.collector_crashed):
    a crash stays an incident and is never started again by the watchdog (its own container row reports it); a collector
    that went down with the PC or Docker is still started (restart "no": nothing else starts it)."""
    # T-2409 (30 Oct 14:44: a web hotfix was undone 30 s later): a container still starting after a deploy's compose up is
    # coming up, not missing. Counting only 'healthy' made the watchdog read the deploy's own new container as a stack
    # that is down (the deploy had already cleared its maintenance flag) and start the whole stack from the older build.
    up = {r.get("service") for r in rows if r.get("status") == "running"
          and r.get("health") in ("healthy", "starting", None, "")}
    day = (window or {}).get("day")
    # T-2344: a collector that rested after today's own work is down on purpose until the next morning start
    resting_feed = FEED if (collector_rested and day and collector_rested >= day) or crashed_feed else frozenset()
    missing = [s for s in TIER1 if s not in up and s not in resting_feed]
    mine = dict(state.get("start") or {})
    if mine.get("day") != day:
        mine = {"day": day, "attempts": []}
    attempts = [float(t) for t in mine.get("attempts") or []]
    when = datetime.fromtimestamp(now, timezone.utc)
    decision = start_decision(when, window=window, rested=rested, stack_up=not missing, maintenance=maintenance,
                              attempts=attempts, deploying=deploying)
    decision["actions"] = []
    # T-3085 (6 Nov: start_failed in a deploy and again right after the rest, from the morning's attempt that had come
    # up): an attempt fails only if it never brought the stack up; a stack down for the night or in a deploy is no failure
    rested_today = bool(rested and day and rested >= day)
    if (attempts and missing and not mine.get("up_logged") and not rested_today and not maintenance and not deploying
            and now - attempts[-1] >= START_GRACE_S and mine.get("failed_logged") != len(attempts)):
        mine["failed_logged"] = len(attempts)
        decision["actions"] = [{"service": s, "action": "report",
                                "reason": f"container not running after the automatic morning start (attempt {len(attempts)})"}
                               for s in missing]
        if not dry_run:
            log_row(state_dir, {"at": when.isoformat(), "event": "start_failed", "attempt": len(attempts),
                                "missing": missing, **({"docker": "not answering"} if engine_down else {})})
    if decision["action"] == "start" and not dry_run:
        mine["attempts"] = attempts + [now]
        mine.pop("up_logged", None)   # T-3085: this attempt has still to bring the stack up
        new_state["start"] = mine
        log_row(state_dir, {"at": when.isoformat(), "event": "start", "attempt": len(attempts) + 1,
                            "reason": decision["reason"], "note": decision.get("note", ""),
                            **({"docker": "not answering: mm start starts Docker Desktop first"} if engine_down else {})})
        launch(START_ARGV)
        decision["result"] = "start launched"
        return decision
    if not missing and attempts and not mine.get("up_logged") and not dry_run:
        mine["up_logged"] = True
        log_row(state_dir, {"at": when.isoformat(), "event": "started", "attempts": len(attempts)})
    # T-2883 (live 5 Nov 2026: Ollama stayed stopped all session): the night rest stops Ollama, but only `mm start`
    # started it again, and the morning start runs `mm start` only when the stack is down. On 5 Nov the overnight
    # deploys had brought the stack up before 08:00, so the morning start saw "the stack is up" and Ollama never came
    # back. Now every run inside the morning-start window also brings the local AI up when the stack is up without it.
    if not missing and not dry_run:
        window_open = start_decision(when, window=window, rested=rested, stack_up=False, maintenance=maintenance,
                                     attempts=[], deploying=deploying)["action"] == "start"
        ai = ai_start_step(mine, now, window_open=window_open,
                           ai_on=ai_always(state_dir.parent) if ai_on is None else ai_on,
                           answering=ollama_answering if ollama_up is None else ollama_up,
                           app=ollama_app if ai_app is None else ai_app, launch=launch, state_dir=state_dir)
        if ai:
            decision["ai"] = ai
    new_state["start"] = mine
    return decision


def recreate_lines(out: str) -> list[str]:
    """T-3599 (14 Nov 2026 15:18: `mm start -NoWait` recreated the running, healthy ideas container and nothing recorded
    why): start-desired prints Run-Docker's restart plan (DeployImages.ps1 Format-MmRestartLine, "T-1707: recreate ...";
    "Recreating only: ..." for a mixed-commit start); do_start kept only failures. These lines, as printed."""
    return [s.strip() for s in str(out or "").splitlines()
            if s.strip().startswith(("T-1707: recreate", "Recreating only:"))]


def feed_ref(smoke_dir: Path = SMOKE_DIR) -> str:
    """T-2442: the collector's commit from its own desired record (desired-collector.json), else
    last-good-collector.txt; '' when neither is known."""
    return next(iter(desired_stack(smoke_dir, DESIRED_COLLECTOR_FILE, services=tuple(FEED),
                                   fallback=last_good(name="last-good-collector.txt")).values()), "")


def vm_restart_feed_step(state: dict, new_state: dict, now: float, *, down_at: float | None, resting: bool,
                         maintenance: bool, deploying: str, morning_start: bool, dry_run: bool, launch,
                         state_dir: Path = STATE_DIR, smoke_dir: Path = SMOKE_DIR) -> dict:
    """T-3598 (14 Nov 2026 14:59: `wsl --shutdown`; Docker started the app containers again (unless-stopped), the
    collector (restart "no", its own project) stayed down until `mm start -NoWait` by hand): a Docker / WSL restart is
    treated like a PC restart. ``down_at``: watchdog.collector_down_with_docker, the FinishedAt of a collector container
    that is STOPPED because Docker restarted under it (never a removed one: a rest or a deploy; never a crash: that
    stays an incident; never a running one). It is started ONCE per stopped container from its existing image
    (`Run-Docker feed-up -StartOnly`: no build, no recreate of a running collector), on any day and at any time, never
    while the stack rests for the night, never inside a deploy, never when the morning start of this run starts the
    stack anyway (``morning_start``). One rest-log line per start. {"action": "start-collector"|"none", "reason"}."""
    mine = dict(state.get("vm_feed") or {})
    new_state["vm_feed"] = mine
    when = datetime.fromtimestamp(now, timezone.utc)

    def no(why: str) -> dict:
        return {"action": "none", "reason": why}
    if down_at is None:
        return no("no collector stopped by a Docker restart")
    if resting:
        return no("the stack rests for the night: scripts\\mm.ps1 start starts it")
    if maintenance:
        return no("a deploy is running (maintenance flag)")
    if deploying:
        return no(f"a deploy holds the deploy lock ({deploying})")
    if morning_start:
        return no("the morning start of this run starts the whole stack")
    if mine.get("down_at") == down_at:
        return no(f"already started once after this Docker restart (at {mine.get('at')}): a collector that does not "
                  "stay up is an incident (scripts\\mm.ps1 start)")
    sha = feed_ref(smoke_dir)
    if not sha:
        return no("no collector record (desired-collector.json, last-good-collector.txt): scripts\\mm.ps1 start")
    stopped = datetime.fromtimestamp(down_at, timezone.utc).isoformat()
    decision = {"action": "start-collector", "sha": sha,
                "reason": f"the collector stopped at {stopped} when Docker / WSL restarted (the app containers came "
                          f"back, it has restart \"no\"): started from its existing image {sha[:8]} (no build)"}
    if dry_run:
        return decision
    mine.update(down_at=down_at, at=when.isoformat())
    log_row(state_dir, {"at": when.isoformat(), "event": "vm_restart_collector_start", "sha": sha[:8],
                        "stopped_at": stopped, "reason": decision["reason"]})
    launch(run_docker("feed-up", "-Ref", sha, "-StartOnly"))
    decision["result"] = "collector start launched"
    return decision


AI_START_RETRY_S = 10 * 60   # T-2883: a local AI that did not answer after a start is tried again 10 min later
AI_START_MAX = 3             # then given up for the day (one rest-log line), never a start every minute


def ollama_answering(url: str = OLLAMA_URL, timeout: float = 3.0) -> bool:   # pragma: no cover - a real local HTTP read
    try:
        with urllib.request.urlopen(f"{url}/api/version", timeout=timeout) as resp:   # noqa: S310 - fixed local URL
            return resp.status == 200
    except (urllib.error.URLError, OSError, TimeoutError, ValueError):
        return False


def ai_start_step(mine: dict, now: float, *, window_open: bool, ai_on: bool, answering, app, launch,
                  state_dir: Path) -> str:
    """T-2883: the watchdog's start of the local AI (Ollama on Windows) while the stack is up. Only inside the
    morning-start window (a session day from MORNING_START until the night rest), only on a machine whose ai-mode is
    `always` (the one per-machine AI switch, deploy/docker/AiMode.ps1), only while Ollama does not answer. Tries at
    most AI_START_MAX times a day, AI_START_RETRY_S apart; each try and the give-up are one rest-log row. Ollama is
    asked only when a start would be allowed. ``mine``: the day's start record (``mine['ai']`` is updated). Returns the
    line said, "" when nothing was done."""
    if not (window_open and ai_on):
        return ""
    rec = dict(mine.get("ai") or {})
    tries = [float(t) for t in rec.get("attempts") or []]
    if rec.get("gave_up"):
        return ""
    if answering():
        if tries and not rec.get("up_logged"):
            rec["up_logged"] = True
            log_row(state_dir, {"at": datetime.fromtimestamp(now, timezone.utc).isoformat(), "event": "ai_started",
                                "attempts": len(tries)})
            mine["ai"] = rec
        return ""
    if tries and now - tries[-1] < AI_START_RETRY_S:
        return ""
    at_iso = datetime.fromtimestamp(now, timezone.utc).isoformat()
    if len(tries) >= AI_START_MAX:
        rec["gave_up"] = True
        mine["ai"] = rec
        line = (f"local AI (Ollama) still not answering after {len(tries)} starts: not tried again today "
                "(start it with scripts\\mm.ps1 start, or Ollama from the Start menu)")
        log_row(state_dir, {"at": at_iso, "event": "ai_start_gave_up", "attempts": len(tries), "result": line})
        return line
    rec["attempts"] = tries + [now]
    mine["ai"] = rec
    found = app()
    if found is None:
        line = "local AI (Ollama) not found (not on PATH, not in the default folder): not started"
    else:
        try:
            launch(ollama_start_argv(found))
            line = f"local AI (Ollama) was not running with the stack up: started {found}"
        except OSError as exc:
            line = f"local AI (Ollama) did not start ({type(exc).__name__})"
    log_row(state_dir, {"at": at_iso, "event": "ai_start", "attempt": len(tries) + 1, "by": "watchdog", "result": line})
    return line


# T-3495 (owner 13 Nov 2026: "ai should go down with stack; only up when required or used"; supersedes T-3220's keep-AI
# nights): the night rest stops ai and Ollama (REST_KEEP_AI_OFF_DAYS=0). They start again only on use or for a short
# scheduled news run, and stop after an idle spell:
#   use   the ideas service marks each AI request (core/ideas/ai_demand.py: <data root>/restart-requests/ai-demand.json,
#         untrusted, read here by size and time only); a mark newer than the last start and at most AI_DEMAND_MAX_AGE_S
#         old while ai is not running starts it;
#   news  while the stack rests (nights, weekends, holidays) ai runs one news batch every AI_NEWS_EVERY_MINUTES: the
#         news clock in ai ticks once at start (aiad.news.job), then the idle stop ends the run;
#   stop  ai the watchdog started (or found running while the stack rests) stops once neither a start nor a mark is
#         newer than AI_IDLE_STOP_MINUTES; never inside the change freeze (the session's AI stays as the stack has it).
# The start and stop are `rest_cycle.py ai-up | ai-down` (Run-Docker.ps1 -Action ai-on | ai-off, Ollama started or
# stopped like `mm start` / the rest), launched hidden by the watchdog; ai joins the resting marker's ``kept`` list
# while it runs, so the stack still reads as resting (watchdog.started_since_rest). The collector is never touched.
AI_DEMAND_FILE = "ai-demand.json"
AI_DEMAND_DIR = "restart-requests"
AI_DEMAND_MAX_AGE_S = 600       # an older mark is not a use now (a watchdog that was off must not start AI for it later)
AI_DEMAND_MAX_BYTES = 512
AI_DEMAND_RETRY_S = 600         # a start that did not bring ai up is tried again this long after it, not every minute
AI_IDLE_STOP_MINUTES = 20       # deploy/ops.conf AI_IDLE_STOP_MINUTES when unset (UNCALIBRATED)
AI_NEWS_EVERY_MINUTES = 180     # deploy/ops.conf AI_NEWS_EVERY_MINUTES when unset (UNCALIBRATED); 0 = no scheduled run


def read_demand(path: Path) -> float | None:
    """The epoch of the newest AI use mark, None when absent or unreadable (untrusted: size-capped, one field)."""
    try:
        with open(path, "rb") as handle:
            body = json.loads(handle.read(AI_DEMAND_MAX_BYTES + 1)[:AI_DEMAND_MAX_BYTES].decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    at = _parse_at(body.get("at")) if isinstance(body, dict) else None
    return at.timestamp() if at else None


def _conf_minutes(conf: dict, key: str, default: int) -> int:
    try:
        return max(0, int(str(conf.get(key, default)).strip()))
    except ValueError:
        return default


def ai_demand_decision(now: float, *, conf: dict, resting: dict | None, ai_running: bool, demand_at: float | None,
                       rec: dict, freeze_held: bool, maintenance: bool, manual_off: bool) -> dict:
    """Pure (T-3495, the block above): {"action": "start" | "stop" | "none", "reason", "by"} for this watchdog run.
    ``rec``: the watchdog's own record (new_state["ai_demand"]: since, by, last_start_at, last_news_at)."""
    def no(why: str) -> dict:
        return {"action": "none", "reason": why}
    if not conf_flag(conf, "AI_ON_USE", True):
        return no("AI start-on-use is off (deploy/ops.conf AI_ON_USE=0)")
    if maintenance:
        return no("a deploy is running")
    idle_s = _conf_minutes(conf, "AI_IDLE_STOP_MINUTES", AI_IDLE_STOP_MINUTES) * 60
    news_s = _conf_minutes(conf, "AI_NEWS_EVERY_MINUTES", AI_NEWS_EVERY_MINUTES) * 60
    last_start = float(rec.get("last_start_at") or 0)
    if ai_running:
        since = rec.get("since")
        if since is None and not resting:
            return no("ai runs with the stack")
        if freeze_held:
            return no("inside the change freeze the AI stays as the stack has it")
        if not idle_s:
            return no("no idle stop (deploy/ops.conf AI_IDLE_STOP_MINUTES=0)")
        last_use = max(float(since or now), float(demand_at or 0))
        idle = now - last_use
        if idle >= idle_s:
            return {"action": "stop", "by": rec.get("by") or "rest",
                    "reason": f"ai idle for {int(idle // 60)} min (deploy/ops.conf AI_IDLE_STOP_MINUTES={idle_s // 60})"}
        return no(f"ai in use (idle {int(idle // 60)} of {idle_s // 60} min)")
    if manual_off:
        return no("the owner turned the AI off today (mm ai off)")
    if last_start and now - last_start < AI_DEMAND_RETRY_S:
        return no("a start was launched less than 10 min ago")
    if demand_at is not None and demand_at > last_start and now - demand_at <= AI_DEMAND_MAX_AGE_S:
        return {"action": "start", "by": "use", "reason": "the AI was asked for while it was not running"}
    if resting and news_s:
        rest_since = _parse_at(resting.get("since"))
        last_news = max(float(rec.get("last_news_at") or 0), rest_since.timestamp() if rest_since else 0)
        if now - last_news >= news_s:
            return {"action": "start", "by": "news",
                    "reason": f"a scheduled news run while the stack rests (every {news_s // 60} min)"}
    return no("not asked for")


def console_python() -> str:
    """Owner, 16 Nov 2026 (consoles popping up): the watchdog runs under pythonw.exe (no console). A Python it starts as
    pythonw again has no console either, so each console child of it (git, docker, wsl.exe, python) without its own
    CREATE_NO_WINDOW opens a visible window. python.exe started with CREATE_NO_WINDOW has one hidden console that every
    child shares, so nothing it starts can open a window. The one helper for every Python the host scripts start."""
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")
    return str(console) if exe.name.lower() == "pythonw.exe" and console.is_file() else str(exe)


AI_UP = [console_python(), str(Path(__file__).resolve()), "ai-up"]
AI_DOWN = [console_python(), str(Path(__file__).resolve()), "ai-down"]


def ai_demand_step(state: dict, new_state: dict, conf: dict, now: float, *, ai_running: bool, resting: dict | None,
                   freeze_held: bool, maintenance: bool, manual_off: bool, launch, dry_run: bool, state_dir: Path,
                   ai_on: bool = False, demand_path: Path | None = None) -> dict:
    """The watchdog's part (every run): decide, then launch ``ai-up`` / ``ai-down`` hidden. Keeps its record in
    new_state["ai_demand"]; one rest-log row per start or stop. ``ai_on``: this machine's ai-mode is always, so once
    the stack is up again (the morning start) a running ai is the stack's, never stopped for idling."""
    rec = dict(state.get("ai_demand") or {})
    if ai_running and not resting and ai_on:
        rec.pop("since", None)
    demand_path = demand_path or state_dir.parent / AI_DEMAND_DIR / AI_DEMAND_FILE
    demand_at = read_demand(demand_path)
    if not ai_running and rec.get("since") is not None and not rec.get("stopping"):
        rec.pop("since", None)   # it stopped by other means (the rest, a deploy, mm ai off): nothing of ours runs
    if ai_running and rec.get("stopping"):
        if now - float(rec["stopping"]) >= AI_DEMAND_RETRY_S:
            rec.pop("stopping", None)   # the stop did not take: decide again
    elif not ai_running:
        rec.pop("stopping", None)
    if ai_running and resting and rec.get("since") is None:
        rec["since"] = now   # found running while the stack rests: the idle clock starts now
    decision = ai_demand_decision(now, conf=conf, resting=resting, ai_running=ai_running, demand_at=demand_at, rec=rec,
                                  freeze_held=freeze_held, maintenance=maintenance, manual_off=manual_off)
    if decision["action"] == "stop" and rec.get("stopping"):
        decision = {"action": "none", "reason": "a stop was launched; waiting for it"}
    if decision["action"] != "none" and not dry_run:
        at_iso = datetime.fromtimestamp(now, timezone.utc).isoformat()
        try:
            launch(AI_UP + ["--by", decision["by"]] if decision["action"] == "start" else AI_DOWN)
            decision["result"] = "launched"
        except OSError as exc:
            decision["result"] = f"not launched ({type(exc).__name__})"
        if decision["action"] == "start":
            rec.update(since=now, by=decision["by"], last_start_at=now)
            if decision["by"] == "news":
                rec["last_news_at"] = now
        else:
            rec["stopping"] = now
        log_row(state_dir, {"at": at_iso, "event": f"ai_{decision['action']}", "by": decision["by"],
                            "reason": decision["reason"], "result": decision["result"]})
    new_state["ai_demand"] = rec
    return decision


def _set_kept(state_dir: Path, add: bool) -> None:
    """ai in (or out of) the resting marker's ``kept`` list, so its start never reads as the stack waking up."""
    marker = read_marker(state_dir, RESTING_FILE)
    if not marker:
        return
    kept = [k for k in marker.get("kept") or [] if k not in KEEP_AI_SERVICES]
    marker["kept"] = kept + list(KEEP_AI_SERVICES) if add else kept
    if not marker["kept"]:
        marker.pop("kept")
    write_marker(state_dir, RESTING_FILE, marker)


def do_ai_up(host, by: str, *, state_dir: Path = STATE_DIR, answering=None, app=None, ref: str | None = None) -> int:
    """T-3495: start Ollama (when it does not answer) and the ai container, for a use or a scheduled news run."""
    _set_kept(state_dir, True)   # BEFORE the start: a watchdog run in between must not read the stack as awake
    said = []
    if not (answering or ollama_answering)():
        found = (app or ollama_app)()
        if found is None:
            said.append("Ollama not found: not started")
        else:
            host.start(ollama_start_argv(found))
            said.append("Ollama started")
    ref = last_good() if ref is None else ref
    code, out = host.run(run_docker("ai-on", *(["-Ref", ref] if ref else [])), timeout=600)
    row = {"at": host.now().isoformat(), "event": "ai_up", "by": by, "exit": code, "ollama": "; ".join(said) or "answering"}
    if code != 0:
        row["detail"] = out.strip().splitlines()[-1][:200] if out.strip() else ""
        _set_kept(state_dir, False)
    log_row(state_dir, row)
    host.say(f"AI {'started' if code == 0 else 'start FAILED'} ({by}); {row['ollama']}")
    return 0 if code == 0 else 1


def do_ai_down(host, *, state_dir: Path = STATE_DIR, ref: str | None = None) -> int:
    """T-3495: stop the ai container after its idle spell; Ollama too while the stack rests (the stack up keeps it)."""
    ref = last_good() if ref is None else ref
    code, out = host.run(run_docker("ai-off", *(["-Ref", ref] if ref else [])), timeout=600)
    stopped = []
    resting = read_marker(state_dir, RESTING_FILE)
    if code == 0 and resting:
        for name in OLLAMA_PROCESSES:
            c, _ = host.run(["taskkill", "/IM", name, "/F"], timeout=60)
            stopped.append(f"{name}: {'stopped' if c == 0 else 'not running'}")
    if code == 0:
        _set_kept(state_dir, False)
    row = {"at": host.now().isoformat(), "event": "ai_down", "exit": code, "ollama": stopped or "kept (the stack is up)"}
    if code != 0:
        row["detail"] = out.strip().splitlines()[-1][:200] if out.strip() else ""
    log_row(state_dir, row)
    host.say(f"AI {'stopped' if code == 0 else 'stop FAILED'}; Ollama: {'; '.join(stopped) or 'kept'}")
    return 0 if code == 0 else 1


NIGHTLY_LOOKAHEAD_DAYS = 15   # days searched for the next morning start (a long holiday run; none = no start to protect)


def next_morning_start(now: datetime, conf: dict, sched, today: dict | None = None) -> tuple[date, str, datetime] | None:
    """The next MORNING_START after ``now`` on a session day: (day, its clock, the moment), None when there is none in
    NIGHTLY_LOOKAHEAD_DAYS. ``today``: the one hold rule's answer for today, when the caller already has it."""
    start_at, end_at = conf.get("MORNING_START") or None, conf.get("FREEZE_END") or None
    ist = POLICY.session_module().IST
    local = now.astimezone(ist)
    first = local.date()
    for offset in range(NIGHTLY_LOOKAHEAD_DAYS):
        day = first + timedelta(days=offset)
        w = today if offset == 0 and today is not None else POLICY.day_window(day, start_at, end_at, sched)
        if not w.get("session") or not w.get("start"):
            continue
        hh, mm = (int(x) for x in w["start"].split(":"))
        begins = datetime(day.year, day.month, day.day, hh, mm, tzinfo=ist)
        if begins > local:   # else today's morning start has passed (and its trading day has ended): the next session's
            return day, w["start"], begins
    return None


def nightly_decision(now: datetime, conf: dict, schedule=POLICY.READ) -> dict:
    """Pure (T-2387, 30 Oct 2026: `mm rest` run at 07:20 on a trading day started the full suite, which ran into the
    08:00 morning start): may the nightly full suite start now? Only in the night: not between a session day's
    MORNING_START and its FREEZE_END (the trading day and its after-close chain, ops.conf anchors resolved by the one hold
    rule), and only when the next MORNING_START is at least NIGHTLY_RUN_MINUTES (ops.conf: the suite's run time) away.
    No clock rule of its own; an unreadable schedule or run time skips it (fail closed).
    {"action": "start"|"skip", "reason"}."""
    try:
        run = int(conf.get("NIGHTLY_RUN_MINUTES") or "")
    except ValueError:
        run = None
    if run is None or run <= 0:
        return {"action": "skip", "reason": "nightly suite skipped: deploy/ops.conf NIGHTLY_RUN_MINUTES is not a number"}
    start_at, end_at = conf.get("MORNING_START") or None, conf.get("FREEZE_END") or None
    sched = POLICY.session_reader(conf) if schedule is POLICY.READ else schedule
    today = POLICY.hold_at(now, start_at, end_at, conf, schedule=sched)
    if today.get("day") is None:
        return {"action": "skip", "reason": "nightly suite skipped: the session schedule (core/shared/session.py) is missing"}
    if today["held"]:
        return {"action": "skip", "reason": f"nightly suite skipped: inside the trading day {today['start']}-{today['end']} IST "
                                            f"(MORNING_START to FREEZE_END)"}
    found = next_morning_start(now, conf, sched, today)
    if found is None:
        return {"action": "start", "reason": f"no morning start in the next {NIGHTLY_LOOKAHEAD_DAYS} days"}
    day, clock, begins = found
    left = (begins - now).total_seconds() / 60
    if left < run:
        return {"action": "skip", "reason": f"nightly suite skipped: too close to the morning start ({day.isoformat()} "
                                            f"{clock} IST is {left:.0f} min away; the suite needs {run} min)"}
    return {"action": "start", "reason": f"the next morning start ({day.isoformat()} {clock} IST) is {left:.0f} min "
                                         f"away; the suite needs {run} min"}


def nightly_row(state_dir: Path, session: str) -> dict | None:
    """T-3304: the newest ``nightly`` rest-log row of ``session`` (the rest's or the watchdog's start or skip), None when
    nothing decided the night's suite for it yet."""
    try:
        lines = (state_dir / REST_LOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("event") == "nightly" and row.get("session") == session:
            return row
    return None


NIGHTLY_FALLBACK_MINUTES = 30   # deploy/ops.conf NIGHTLY_FALLBACK_MINUTES when unset or not a number
NIGHTLY_RETRY_S = 5 * 60        # T-3486: a launch that failed is tried again this long after it
NIGHTLY_LAUNCH_ATTEMPTS = 3      # per session; then one nightly_gave_up row


def nightly_step(state: dict, new_state: dict, conf: dict, now: float, *, dry_run: bool, schedule, launch,
                 state_dir: Path = STATE_DIR) -> dict:
    """T-3304 (the rest was held 6-12 Nov, so the suite that only the rest started never ran): the nightly full suite no
    longer depends on the rest. The watchdog (every run, resting or not) starts it once per closed session when nothing
    started it yet (no ``nightly`` rest-log row for the session: the rest writes one when it decides) and the night's
    last start time for it is near: from NIGHTLY_FALLBACK_MINUTES before ``rest_latest`` (NIGHTLY_RUN_MINUTES before the
    next MORNING_START) on, while ``nightly_decision`` still says start. {"action": "start"|"none", "reason"}."""
    mine = dict(state.get("nightly") or {})
    new_state["nightly"] = mine
    when = datetime.fromtimestamp(now, timezone.utc)
    session = newest_closed_session(when, schedule)
    if session is None:
        return {"action": "none", "reason": "no closed trading session (or the session schedule is unreadable)"}
    key = session.isoformat()
    if mine.get("session") == key:
        return {"action": "none", "reason": f"the nightly suite of {key} was started by the watchdog"}
    earlier = nightly_row(state_dir, key)
    if earlier is not None:
        return {"action": "none", "reason": f"the nightly suite of {key} was decided by the {earlier.get('by')}"}
    latest = rest_latest(when, conf, schedule)
    if latest is None:
        return {"action": "none", "reason": "deploy/ops.conf gives no latest time (MORNING_START, NIGHTLY_RUN_MINUTES)"}
    try:
        fallback = int(str(conf.get("NIGHTLY_FALLBACK_MINUTES") or "").strip())
    except ValueError:
        fallback = NIGHTLY_FALLBACK_MINUTES
    fallback = fallback if fallback > 0 else NIGHTLY_FALLBACK_MINUTES
    if when < latest - timedelta(minutes=fallback):
        return {"action": "none", "reason": f"the rest starts the nightly suite of {key}; the watchdog starts it itself "
                                            f"from {fallback} min before its latest start"}
    decision = nightly_decision(when, conf, schedule)
    if decision["action"] != "start":
        return {"action": "none", "reason": decision["reason"]}
    if dry_run:
        return {"action": "start", "reason": decision["reason"], "result": "dry run"}
    # T-3486 (review 13 Nov 2026): the row said started and the session was marked BEFORE launch(), so a launch that
    # raised still read as started and was never tried again. Now the row follows a successful launch; a failed one
    # writes a nightly_failed row and is tried again NIGHTLY_RETRY_S later, at most NIGHTLY_LAUNCH_ATTEMPTS per session.
    failed = mine.get("failed") if isinstance(mine.get("failed"), dict) and mine["failed"].get("session") == key else {}
    tries = int(failed.get("n") or 0)
    last = _parse_at(failed.get("at"))
    if last is not None and (when - last).total_seconds() < NIGHTLY_RETRY_S:
        return {"action": "none", "reason": f"the nightly suite of {key} failed to start ({failed.get('reason')}); "
                                            f"tried again {NIGHTLY_RETRY_S // 60} min after it"}
    try:
        launch(NIGHTLY)
    except Exception as exc:   # noqa: BLE001 - any launch failure is a row and a bounded retry, never a silent stop
        why = f"{type(exc).__name__}: {exc}"[:200]
        tries += 1
        mine["failed"] = {"session": key, "n": tries, "at": when.isoformat(), "reason": why}
        gave_up = tries >= NIGHTLY_LAUNCH_ATTEMPTS
        if gave_up:   # no more tries for this session: the session is marked so later runs stay quiet
            mine.update({"session": key, "at": when.isoformat()})
        log_row(state_dir, {"at": when.isoformat(), "event": "nightly_gave_up" if gave_up else "nightly_failed",
                            "session": key, "by": "watchdog", "attempt": tries, "reason": why})
        return {"action": "start", "reason": decision["reason"],
                "result": f"nightly launch failed ({why}): " + ("not tried again" if gave_up
                                                               else f"tried again in {NIGHTLY_RETRY_S // 60} min"),
                "incident": {"service": "nightly-suite", "action": "report",
                             "reason": f"the nightly full suite of {key} did not start (attempt {tries}): {why}"}}
    mine.pop("failed", None)
    mine.update({"session": key, "at": when.isoformat()})
    log_row(state_dir, {"at": when.isoformat(), "event": "nightly", "session": key, "by": "watchdog", "started": True,
                        "attempt": tries + 1,
                        "reason": f"the night rest of {key} had not started the suite: {decision['reason']}"})
    return {"action": "start", "reason": decision["reason"], "result": "nightly full suite started"}


def launch_hidden(argv: list[str]) -> None:   # pragma: no cover - process start on Windows
    subprocess.Popen(argv, cwd=ROOT, creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ── the commands (rest, start); Host is the one seam to the machine (tests pass a fake) ─────────────────────────────
class Host:   # pragma: no cover - real processes and HTTP; the flows below are tested with a fake
    def run(self, argv: list[str], timeout: float = 3600) -> tuple[int, str]:
        try:
            done = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=timeout, check=False, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError) as exc:
            return 1, f"{type(exc).__name__}: {exc}"
        return done.returncode, (done.stdout or "") + (done.stderr or "")

    def http(self, url: str, timeout: float = 10) -> tuple[int | None, object]:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                raw = resp.read()
                try:
                    return resp.status, json.loads(raw)
                except ValueError:
                    return resp.status, None
        except urllib.error.HTTPError as exc:
            return exc.code, None
        except (urllib.error.URLError, OSError, TimeoutError):
            return None, None

    def start(self, argv: list[str]) -> None:
        subprocess.Popen(argv, cwd=ROOT, creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def say(self, line: str) -> None:
        print(f"[mm] {line}", flush=True)


def run_docker(action: str, *extra: str) -> list[str]:
    """Known problem 3: Run-Docker.ps1 always as a child powershell.exe -File."""
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(ROOT / "deploy" / "docker" / "Run-Docker.ps1"), "-Action", action, *extra]


def ai_always(data_root: Path = DATA_ROOT) -> bool:
    try:
        return (data_root / "ai-mode").read_text(encoding="utf-8").strip().lower() == "always"
    except OSError:
        return False


def last_good(root: Path = ROOT, name: str = "last-good.txt") -> str:
    try:
        return (root / "local-data" / "deploy-smoke" / name).read_text(encoding="utf-8").split()[0].strip()
    except (OSError, IndexError):
        return ""


def desired_stack(smoke_dir: Path = SMOKE_DIR, name: str = DESIRED_FILE, *, services=(), fallback: str = "") -> dict[str, str]:
    """T-2442: service -> sha8 that should run (desired.json, written only by scripts\\mm.ps1 deploy / rollback / hotfix;
    desired-collector.json by deploy collector); the same rule as DesiredStack.ps1 Get-MmDesiredMap. While the record
    says 'deploying' (a deploy not checked yet, or one that was interrupted) each service's previous commit (prev) is the
    answer, never the unverified one. Each of ``services`` the record does not name gets ``fallback`` (last-good.txt).
    {} when nothing is known."""
    out: dict[str, str] = {}
    try:
        body = json.loads((smoke_dir / name).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        body = None
    if isinstance(body, dict) and isinstance(body.get("services"), dict):
        deploying = body.get("state") == "deploying"
        for k, v in body["services"].items():
            if not isinstance(v, dict):
                continue
            sha = str(v.get("prev" if deploying else "sha8") or "").lower()
            if re.fullmatch(r"[0-9a-f]{7,40}", sha):
                out[k] = sha
    fb = str(fallback or "").strip().lower()[:8]
    if re.fullmatch(r"[0-9a-f]{7,8}", fb):
        for k in services:
            out.setdefault(k, fb)
    return out


class DeployLockBusy(Exception):
    """T-2442: the one deploy lock is held by another deploy / rollback / hotfix / start / rest (the message names it)."""


def _lock_held(path: Path) -> bool:
    """Windows: the holder keeps the file open for writing with read sharing only, so a second writer is refused; a
    crashed holder's handle closed with its process (the file stays, the lock does not). Elsewhere: never held (the
    deploy scripts are Windows only). The probe holds a write handle for a moment only: Enter-MmDeployLock retries for
    a few seconds, so it is never refused by this probe."""
    if os.name != "nt":
        return False
    try:
        with path.open("r+b"):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def _pid_alive(pid: int) -> bool:
    """Is process ``pid`` running? Windows: OpenProcess + GetExitCodeProcess (never os.kill: on Windows it terminates)."""
    if pid <= 0:
        return False
    if os.name == "nt":   # pragma: no cover - Windows only
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        handle = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5           # access denied: it exists
        code = wintypes.DWORD()
        try:
            ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
        finally:
            k32.CloseHandle(handle)
        return bool(ok) and code.value == 259             # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_max_minutes(conf: dict | None = None) -> float:
    """deploy/ops.conf DEPLOY_LOCK_MAX_MINUTES (a deploy holding the lock longer than this reads as stale)."""
    try:
        conf = POLICY.load_conf() if conf is None else conf
        return float(str(conf.get("DEPLOY_LOCK_MAX_MINUTES") or DEPLOY_LOCK_MAX_MINUTES))
    except Exception:   # noqa: BLE001 - an unreadable conf keeps the documented default
        return float(DEPLOY_LOCK_MAX_MINUTES)


def deploy_lock_state(smoke_dir: Path = SMOKE_DIR, probe=_lock_held, *, max_minutes: float | None = None,
                      now: datetime | None = None, alive=_pid_alive) -> dict:
    """T-2442: the one deploy lock as {held, stale, holder, reason}. held = a process holds it now. stale (review 30 Oct):
    held, but its process is gone or it has been held for more than DEPLOY_LOCK_MAX_MINUTES (deploy/ops.conf): readers
    then stop waiting for it and the watchdog raises one incident. A body that is not a JSON object is 'unreadable', never
    an error."""
    out = {"held": False, "stale": False, "holder": "", "reason": ""}
    path = smoke_dir / DEPLOY_LOCK
    if not path.exists() or not probe(path):
        return out
    out["held"] = True
    try:
        body = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    except (OSError, ValueError):
        body = None
    if not isinstance(body, dict):
        out["holder"] = "another deploy (holder unreadable)"
        return out
    pid = body.get("pid")
    out["holder"] = (f"{body.get('action', '?')} {body.get('sha', '')}".strip()
                     + (f" (process {pid})" if pid else "") + f" since {body.get('since', '?')}")
    limit = lock_max_minutes() if max_minutes is None else float(max_minutes)
    if isinstance(pid, int) and not isinstance(pid, bool) and not alive(pid):
        out.update(stale=True, reason=f"its process {pid} is gone")
        return out
    try:
        since = datetime.fromisoformat(str(body.get("since")))
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        age = ((now or datetime.now(timezone.utc)) - since).total_seconds() / 60
    except (TypeError, ValueError):
        age = None
    if age is not None and age > limit:
        out.update(stale=True, reason=f"held for more than {limit:g} min (deploy/ops.conf DEPLOY_LOCK_MAX_MINUTES)")
    return out


def deploy_lock(smoke_dir: Path = SMOKE_DIR, probe=_lock_held, *, max_minutes: float | None = None) -> str:
    """T-2442: '' when no deploy / rollback / hotfix / collector deploy / start / rest holds the one deploy lock (or the
    lock is stale), else the holder in one line."""
    state = deploy_lock_state(smoke_dir, probe, max_minutes=max_minutes)
    return state["holder"] if state["held"] and not state["stale"] else ""


class _NoLock:
    def close(self) -> None:
        pass


def acquire_deploy_lock(smoke_dir: Path, action: str, sha: str = "", *, wait_s: float = 5.0, sleep=time.sleep):
    """T-2442 review (MEDIUM a): take the same lock DesiredStack.ps1 Enter-MmDeployLock takes (Windows: the file open for
    reading and writing, shared for reading only; the body names the holder). Returns an object to close(); raises
    DeployLockBusy naming the holder after ``wait_s`` (a reader's probe holds the file for a moment only). Elsewhere a
    no-op (the deploy scripts are Windows only)."""
    if os.name != "nt":
        return _NoLock()
    import ctypes   # pragma: no cover - Windows only below
    import msvcrt
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE)
    invalid = wintypes.HANDLE(-1).value
    smoke_dir.mkdir(parents=True, exist_ok=True)
    path = smoke_dir / DEPLOY_LOCK
    deadline = time.monotonic() + wait_s
    while True:
        handle = k32.CreateFileW(str(path), 0x80000000 | 0x40000000, 0x1, None, 4, 0x80, None)   # RW, share read, OPEN_ALWAYS
        if handle and handle != invalid:
            fh = os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDWR), "r+b", buffering=0)
            body = {"action": action, "sha": sha, "pid": os.getpid(), "by": os.environ.get("USERNAME", ""),
                    "since": datetime.now(timezone.utc).astimezone().isoformat()}
            fh.truncate(0)
            fh.write(json.dumps(body).encode("utf-8"))
            return fh
        if ctypes.get_last_error() != 32 or time.monotonic() >= deadline:   # 32: sharing violation (held)
            holder = deploy_lock_state(smoke_dir).get("holder") or "holder unknown"
            raise DeployLockBusy(holder)
        sleep(0.2)


def do_rest(host, session: str, *, state_dir: Path = STATE_DIR, freeze_held: bool, conf: dict | None = None,
            schedule=POLICY.READ, smoke_dir: Path = SMOKE_DIR, locker=None, wslconfig: Path | None = None,
            mutex=None) -> int:
    """Stop the production stack and the local AI for the night (the watchdog starts it; the owner may run it too).
    The nightly full suite starts only when ``nightly_decision`` says the night has room for it (T-2387)."""
    locker = locker or acquire_deploy_lock
    if freeze_held:
        host.say("refused: the stack is never stopped inside the change freeze (market hours)")
        return 2
    # T-3899 (17 Nov 2026 08:01:39 IST: `mm rest` run by hand one minute after MORNING_START stopped the whole stack,
    # the collector too; the watchdog's morning start brought it back 4 s later, the collector at 08:03, 12 minutes
    # before the freeze). The watchdog's own rest is refused from MORNING_START (T-3443, rest_refusal); a rest by hand
    # was refused only from FREEZE_START. Same window now: a rest in it is undone at once by the morning start, so it
    # only costs a stop and start of every service. Before MORNING_START and after FREEZE_END nothing changes.
    conf = POLICY.load_conf() if conf is None else conf
    sched = POLICY.session_reader(conf) if schedule is POLICY.READ else schedule
    today = trading_day_hold(host.now(), conf, sched)
    # no MORNING_START in ops.conf = no morning start to undo the rest: only the freeze above refuses, as before
    if conf.get("MORNING_START") and today.get("day") is not None and today["held"]:
        host.say(f"refused: {today['day']} is a trading day and its morning start ({today['start']} IST) has passed: "
                 f"the stack stays up until {today['end']} IST (the watchdog would start it again at once). "
                 "The night rest comes after the after-close chain.")
        return 2
    try:   # T-2442: the rest holds the one deploy lock, so a deploy and the rest never run at once
        lock = locker(smoke_dir, "rest", session)
    except DeployLockBusy as busy:
        host.say(f"refused: a deploy is running ({busy}); the watchdog tries the rest again after it")
        # T-2625: the outcome row the watchdog reads to try again (a refusal wrote nothing before)
        log_row(state_dir, {"at": host.now().isoformat(), "event": "rest", "session": session, "docker_down_exit": None,
                            "refused": f"a deploy holds the deploy lock ({busy})"[:200]})
        return 2
    try:
        return _rest(host, session, state_dir=state_dir, conf=conf, schedule=sched, wslconfig=wslconfig, mutex=mutex)
    finally:
        lock.close()


def keep_ai_tonight(session: str, conf: dict, schedule, *, ai_on: bool, now: datetime) -> dict:
    """Pure (T-3220, owner 7 Nov 2026: "keep AI up for news: on weekend and holiday nights the rest stops everything
    except the AI service, so news keeps collecting and cleaning. Ollama embeds as usual"): does the rest after
    ``session`` keep the ai container and Ollama running? Yes when ops.conf REST_KEEP_AI_OFF_DAYS is on (default 1), the
    machine's ai-mode is always (the ai container runs: ``ai_on``) and the next session is not the calendar day after
    ``session`` (a Friday, a pre-holiday, a special-session gap). T-3443: the next session counts from ``now`` (the day
    of the next MORNING_START after it, ``next_morning_start``), never from the rested session, so a rest after
    midnight says the session is today. An unreadable schedule or session is a full rest (the old behaviour)."""
    if not conf_flag(conf, "REST_KEEP_AI_OFF_DAYS", True):
        return {"keep": False, "reason": "full rest (deploy/ops.conf REST_KEEP_AI_OFF_DAYS=0)"}
    if not ai_on:
        return {"keep": False, "reason": "full rest (this machine's ai-mode is on-demand: no news container to keep)"}
    ms = POLICY.session_module()
    try:
        day = date.fromisoformat(str(session))
    except ValueError:
        day = None
    found = next_morning_start(now, conf, schedule) if schedule is not None and ms is not None else None
    if found is None or day is None:
        return {"keep": False, "reason": "full rest (the session schedule or the session could not be read)"}
    following = found[0]
    if following <= day + timedelta(days=1):
        today = now.astimezone(ms.IST).date()
        when = "today" if following == today else "tomorrow"
        return {"keep": False, "reason": f"full rest (the next session is {when}, {following.isoformat()})"}
    return {"keep": True, "reason": f"the next session is {following.isoformat()}: the ai service and Ollama keep "
                                    "running for news (deploy/ops.conf REST_KEEP_AI_OFF_DAYS)"}


def _rest(host, session: str, *, state_dir: Path, conf: dict | None, schedule, ai_on: bool | None = None,
          wslconfig: Path | None = None, mutex=None) -> int:
    conf = POLICY.load_conf() if conf is None else conf
    sched = POLICY.session_reader(conf) if schedule is POLICY.READ else schedule
    keep = keep_ai_tonight(session, conf, sched, ai_on=ai_always(state_dir.parent) if ai_on is None else ai_on,
                           now=host.now())
    kept = list(KEEP_AI_SERVICES) if keep["keep"] else []
    marker = {"session": session, "since": host.now().isoformat(), "by": "mm rest"}
    if kept:
        marker["kept"] = kept   # the watchdog: these run on purpose while resting (watchdog.started_since_rest)
    write_marker(state_dir, RESTING_FILE, marker)
    if kept:
        host.say(f"resting after the after-close chain of {session}: stopping the production stack except "
                 f"{', '.join(kept)} ({keep['reason']})")
        code, out = host.run(run_docker("down", "-Service", ",".join(s for s in APP_SERVICES if s not in kept)))
    else:
        host.say(f"resting after the after-close chain of {session}: stopping the production stack (volumes and images stay)")
        code, out = host.run(run_docker("down"))
    row = {"at": host.now().isoformat(), "event": "rest", "session": session, "docker_down_exit": code,
           "keep_ai": keep["reason"]}
    if kept:
        row["kept"] = kept
    if code != 0:
        clear_marker(state_dir, RESTING_FILE)   # the watchdog must see and report what still runs
        row["detail"] = out.strip().splitlines()[-1][:200] if out.strip() else ""
        log_row(state_dir, row)
        host.say(f"stack stop FAILED (Run-Docker exit {code}); nothing else stopped")
        return 1
    # T-3220: kept for the news job's embeddings (nomic-embed-text); an idle chat model unloads on its own keep-alive
    stopped = ["Ollama kept running (news embeddings)"] if kept else []
    for name in () if kept else OLLAMA_PROCESSES:   # the local AI: Ollama on Windows (the ai container stopped with the stack)
        c, _ = host.run(["taskkill", "/IM", name, "/F"], timeout=60)
        stopped.append(f"{name}: {'stopped' if c == 0 else 'not running'}")
    row["ollama"] = stopped
    # T-3804: the night size while the stack is stopped anyway, before the nightly suite (a WSL restart would end it);
    # this process already holds the deploy lock. Not while the ai service keeps running for news.
    if kept:
        row["vm_size"] = "not switched: the ai service keeps running tonight"
    else:
        vm = do_vm_size(host, conf=conf, schedule=sched, state_dir=state_dir, wslconfig=wslconfig, by="mm rest",
                        locker=lambda *a, **k: _NoLock(), quiet_unknown=True, mutex=mutex or mutex_busy)
        row["vm_size"] = {0: "at the night size or not switched here", 1: "switch failed (vm_size row)"}.get(
            vm, "not switched (vm_size row)")
    row["vm_switch"] = vm_switch_line()   # review N3: whether switching is on in this process, and from where
    # T-2123: the night is the full suite's time (Playwright included, off-market, a report and never a release
    # blocker): `mm nightly` runs it on develop in the background; its failures become board tickets. T-2387: only when
    # it can finish before the next morning start.
    nightly = nightly_decision(host.now(), conf, sched)
    earlier = nightly_row(state_dir, session)
    if earlier is not None and earlier.get("started"):   # T-3304: the watchdog already started it for this session
        row["nightly"] = f"full suite already started for {session} ({earlier.get('by')}, {earlier.get('at')})"
        said = row["nightly"]
    elif nightly["action"] == "start":
        host.start(NIGHTLY)
        row["nightly"] = f"full suite started (scripts\\mm.ps1 nightly): {nightly['reason']}"
        said = "nightly full suite started"
    else:
        row["nightly"] = nightly["reason"]
        said = nightly["reason"]
    if earlier is None:   # T-3304: what decided the night's suite for this session (the watchdog's nightly_step reads it)
        log_row(state_dir, {"at": host.now().isoformat(), "event": "nightly", "session": session, "by": "rest",
                            "started": nightly["action"] == "start", "reason": nightly["reason"]})
    log_row(state_dir, row)
    host.say(f"stack stopped{' except ' + ', '.join(kept) if kept else ''}; local AI: {'; '.join(stopped)}; {said}. "
             "Morning: scripts\\mm.ps1 start")
    return 0


def do_collector_rest(host, session: str, *, state_dir: Path = STATE_DIR, freeze_held: bool,
                      smoke_dir: Path = SMOKE_DIR, locker=None, conf: dict | None = None, schedule=POLICY.READ) -> int:
    """T-2344: stop only the collector's project once its after-close work is done (the app stack keeps running and
    rests after the whole chain; the morning start brings both up). Run-Docker refuses it in the freeze as well.
    T-2442: under the one deploy lock, like the full rest."""
    if freeze_held:
        host.say("refused: the collector is never stopped inside the change freeze (market hours)")
        return 2
    # T-4154 (19 Nov 2026): the full rest by hand is refused from the morning start of a trading day (T-3899), but
    # `mm rest-collector` was still accepted between the morning start and the freeze (08:00-08:15): it stopped the
    # collector minutes before the session and the watchdog started it again. The same window, the same rule; the
    # watchdog's own collector rest comes after the close, where nothing changes.
    conf = POLICY.load_conf() if conf is None else conf
    sched = POLICY.session_reader(conf) if schedule is POLICY.READ else schedule
    today = trading_day_hold(host.now(), conf, sched)
    if conf.get("MORNING_START") and today.get("day") is not None and today["held"]:
        host.say(f"refused: {today['day']} is a trading day and its morning start ({today['start']} IST) has passed: "
                 f"the collector stays up until {today['end']} IST (the watchdog would start it again at once). "
                 "Its rest comes after its after-close work.")
        return 2
    try:
        lock = (locker or acquire_deploy_lock)(smoke_dir, "rest-collector", session)
    except DeployLockBusy as busy:
        host.say(f"refused: a deploy is running ({busy}); the watchdog tries the collector rest again after it")
        log_row(state_dir, {"at": host.now().isoformat(), "event": "collector_rest", "session": session,
                            "docker_down_exit": None, "refused": f"a deploy holds the deploy lock ({busy})"[:200]})
        return 2
    try:
        return _collector_rest(host, session, state_dir=state_dir)
    finally:
        lock.close()


def _collector_rest(host, session: str, *, state_dir: Path) -> int:
    host.say(f"the collector's after-close work of {session} is done: stopping its project {FEED_PROJECT} "
             "(the app stack keeps running until the chain ends)")
    code, out = host.run(run_docker("feed-down"))
    row = {"at": host.now().isoformat(), "event": "collector_rest", "session": session, "docker_down_exit": code}
    if code != 0:
        row["detail"] = out.strip().splitlines()[-1][:200] if out.strip() else ""
        log_row(state_dir, row)
        host.say(f"collector stop FAILED (Run-Docker exit {code})")
        return 1
    log_row(state_dir, row)
    host.say("collector stopped. Morning: scripts\\mm.ps1 start (starts both projects)")
    return 0


def _healthy(host) -> tuple[bool, list[str]]:
    status = {}
    for project in (PROJECT, FEED_PROJECT):   # T-2123: the app project and the collector's own project
        # compose-made containers only: an ad-hoc `docker run` of a service image carries its project label too
        code, out = host.run(["docker", "ps", "--filter", f"label=com.docker.compose.project={project}",
                              "--filter", "label=com.docker.compose.container-number", "--format", "{{.Label \"com.docker.compose.service\"}} {{.Status}}"], timeout=60)
        for line in out.splitlines() if code == 0 else []:
            name, _, rest = line.strip().partition(" ")
            if name:
                status[name] = rest
    missing = [s for s in TIER1 if "(healthy)" not in status.get(s, "")]
    return not missing, missing


COLLECTOR_CONTAINER = f"{PROJECT}-collector"
_NOISE = re.compile(r"^\s*(\+|At line|At .*\.ps1:\d+|CategoryInfo|FullyQualifiedErrorId|~+$)")


def error_line(out: str) -> str:
    """The line of a failed child run that says why: a PowerShell throw ends with its '+ CategoryInfo' and
    '+ FullyQualifiedErrorId' lines, which the old "last line" showed instead of the reason (4 Nov collector start)."""
    lines = [ln.strip() for ln in (out or "").strip().splitlines() if ln.strip() and not _NOISE.match(ln)]
    return lines[-1][:200] if lines else ""


def collector_running(host, sha8: str, name: str = COLLECTOR_CONTAINER) -> dict:
    """Is the collector container running, on which image, with which health. Read-only (docker inspect, docker image
    inspect): {"running", "health", "on_desired" (True / False / None unknown), "line"}."""
    code, out = host.run(["docker", "inspect", "--type", "container", name], timeout=60)
    try:
        doc = (json.loads(out) or [{}])[0] if code == 0 else {}
    except (ValueError, IndexError, TypeError):
        doc = {}
    state = doc.get("State") or {}
    if not state.get("Running"):
        return {"running": False, "health": None, "on_desired": None, "line": "not running"}
    health = (state.get("Health") or {}).get("Status") or "no healthcheck"
    want = f"marketmind/collector:{sha8[:8]}" if sha8 else ""
    on_desired = None
    if want:
        c, wanted_id = host.run(["docker", "image", "inspect", "-f", "{{.Id}}", want], timeout=60)
        if c == 0 and wanted_id.strip():
            on_desired = wanted_id.strip() == str(doc.get("Image") or "").strip()
    if on_desired is False:
        line = (f"already running ({health}) but NOT on {want} (the collector's record): it changes only with "
                "scripts\\mm.ps1 deploy collector <sha>, off-market")
    else:
        line = f"already running on {want or 'its image'} ({health}): nothing to start"
    return {"running": True, "health": health, "on_desired": on_desired, "line": line}


def ollama_app() -> Path | None:
    """The Ollama tray app: on PATH (the installer adds its folder), else the per-user default install; None if absent."""
    found = shutil.which("ollama app.exe") or shutil.which("ollama app")
    if found:
        return Path(found)
    default = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama app.exe"
    return default if default.is_file() else None


def ollama_start_argv(app: Path) -> list[str]:
    """Owner, 16 Nov 2026 ("one ... Ollama terminal keeps popping up"): the tray app (a windowed program) opened its window
    on every automatic start; CREATE_NO_WINDOW hides only console programs. Start its server instead, ``ollama.exe serve``
    next to the app (a console program, so Host.start keeps it windowless; it reads the same OLLAMA_* user settings);
    the app only when that server is missing."""
    server = Path(app).with_name("ollama.exe")
    return [str(server), "serve"] if server.is_file() else [str(app)]


# ── 11 Nov 2026 incident: the Docker engine itself was not running ───────────────────────────────────────────────────
# 16:01:47 IST the PC was restarted from the Start menu; Docker Desktop came back with the stack at 16:03; at 16:12:23 it
# was quit from its own window (its log: "[APP] Quitting whole Docker Desktop"). Every automatic morning start after it
# (16:12-21:14, seven attempts) ran `mm start`, which assumed a running engine: start-desired failed at once on the
# missing engine, the output went nowhere, and the watchdog only waited for the next attempt. The stack came back at
# 21:44 when the owner opened Docker Desktop by hand (its containers restart by their unless-stopped policy).
# Now `mm start` (the watchdog's start and the owner's) first makes sure the engine answers: when `docker version`
# fails it opens Docker Desktop and waits for the engine (ENGINE_WAIT_MINUTES), and says so; every start writes what it
# said to <state>/mm-start.log.
ENGINE_WAIT_MINUTES = 6          # Docker Desktop's engine answered 4-5 s after its start on 11 Nov; minutes of margin
START_LOG = "mm-start.log"
START_LOG_MAX_BYTES = 512 * 1024   # the log keeps its newest half when it grows past this


def docker_desktop_app() -> Path | None:
    """Docker Desktop's executable: the per-user install (this PC: %LOCALAPPDATA%\\Programs\\DockerDesktop), else the
    machine-wide default; None when neither exists."""
    for base, rel in ((os.environ.get("LOCALAPPDATA", ""), ("Programs", "DockerDesktop", "Docker Desktop.exe")),
                      (os.environ.get("ProgramFiles", r"C:\Program Files"), ("Docker", "Docker", "Docker Desktop.exe"))):
        if base:
            path = Path(base, *rel)
            if path.is_file():
                return path
    return None


def engine_answering(host) -> bool:
    """Does the Docker engine answer? `docker version` exits non-zero when the CLI cannot reach the engine."""
    code, _ = host.run(["docker", "version", "--format", "{{.Server.Version}}"], timeout=30)
    return code == 0


def desktop_start_argv(app: Path) -> list[str]:
    """10 Dec 2026 04:57:31 IST: the Claude desktop app updated itself, Windows ended every process of its app container,
    and Docker Desktop was one of them: an agent session's `mm start` at 04:02 had started it as its own child. The
    nightly snapshot died with "unexpected EOF". So Docker Desktop is handed to the Windows shell (explorer), which starts
    it outside the caller's process tree and job; never `docker desktop start` and never a direct child process."""
    return ["explorer.exe", str(app)]


def ensure_engine(host, *, state_dir: Path, wait_minutes: float = ENGINE_WAIT_MINUTES, poll_seconds: float = 15,
                  app=docker_desktop_app, mutex=None) -> tuple[bool, str]:
    """(engine answers, plain line). A silent engine gets Docker Desktop started once, then is polled until it answers
    or ``wait_minutes`` pass. One rest-log row when Docker Desktop had to be started."""
    if engine_answering(host):
        return True, "the Docker engine answers"
    if (mutex or mutex_busy)(COMPACT_MUTEX):
        return False, "a disk compact is running: Docker stays stopped until it has finished"
    exe = app()
    if exe is None:
        line = "the Docker engine does not answer and Docker Desktop was not found: start Docker Desktop by hand"
        log_row(state_dir, {"at": host.now().isoformat(), "event": "engine_start", "result": "not found"})
        return False, line
    host.say(f"the Docker engine does not answer: starting Docker Desktop ({exe}) and waiting up to {wait_minutes:g} min")
    try:
        host.start(desktop_start_argv(exe))
    except OSError as exc:
        log_row(state_dir, {"at": host.now().isoformat(), "event": "engine_start", "result": f"could not start: {type(exc).__name__}"})
        return False, f"Docker Desktop did not start ({type(exc).__name__})"
    started = host.now()
    deadline = started + timedelta(minutes=wait_minutes)
    while True:
        host.sleep(poll_seconds)
        if engine_answering(host):
            secs = (host.now() - started).total_seconds()
            log_row(state_dir, {"at": host.now().isoformat(), "event": "engine_start", "result": "answering",
                                "seconds": round(secs)})
            return True, f"Docker Desktop started; the engine answers after {secs:.0f} s"
        if host.now() >= deadline:
            log_row(state_dir, {"at": host.now().isoformat(), "event": "engine_start", "result": "no answer",
                                "waited_minutes": wait_minutes})
            return False, (f"Docker Desktop was started but its engine did not answer within {wait_minutes:g} min "
                           "(Docker Desktop's window / logs; the watchdog tries again)")


# Owner 10 Dec 2026 ("add it"; the Docker VM froze at 11:00 IST and the watchdog only logged it until 14:08): an engine
# that stays silent is restarted by the watchdog, and the owner is told on screen (the app's own alerts are in Docker).
ENGINE_SILENT_RESTART_S = 5 * 60     # silent this long (a slow deploy or a busy minute is shorter)
ENGINE_RESTART_MAX = 2               # restarts within the window below, then it is the owner's turn
ENGINE_RESTART_WINDOW_S = 3 * 3600
ENGINE_NOTE_S = 3600                 # how long the app shows "Docker was restarted"
ENGINE_PROCESSES = ("Docker Desktop.exe", "com.docker.backend.exe", "com.docker.build.exe", "docker.exe")


def engine_restart_argv() -> list[str]:
    return [console_python(), str(Path(__file__).resolve()), "engine-restart"]


def popup_argv(text: str) -> list[str]:
    """A Windows message box that stays until closed (Windows Home has no msg.exe)."""
    safe = text.replace("'", "")
    return ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
            f"(New-Object -ComObject WScript.Shell).Popup('{safe}',0,'MarketMind',48) | Out-Null"]


def engine_recover_step(state: dict, new_state: dict, now: float, *, silent: bool, resting: bool, busy: str,
                        launch, state_dir: Path = STATE_DIR, mutex=None) -> dict:
    """One watchdog run's decision about a silent Docker engine (``docker ps`` failed or timed out). Restarts it after
    ENGINE_SILENT_RESTART_S unless the stack rests, a deploy runs (``busy``) or a disk compact holds Docker down.
    ``alert``: the app's service alert for ENGINE_NOTE_S after the engine answered again; ``incident``: a log row."""
    mine = dict(state.get("engine") or {})
    new_state["engine"] = mine
    when = datetime.fromtimestamp(now, timezone.utc)
    recent = [t for t in mine.get("restarts") or [] if now - t < ENGINE_RESTART_WINDOW_S]
    mine["restarts"] = recent

    def clock(t: float) -> str:
        return datetime.fromtimestamp(t, POLICY.session_module().IST).strftime("%H:%M")

    if not silent:
        down = mine.pop("down_since", None)
        mine.pop("gave_up", None)
        if down and recent and recent[-1] >= down:
            mine["recovered"] = {"since": down, "at": now}
        done = mine.get("recovered")
        if not done or now - done["at"] >= ENGINE_NOTE_S:
            mine.pop("recovered", None)
            return {"action": "none", "reason": "the engine answers"}
        since = datetime.fromtimestamp(done["since"], timezone.utc).isoformat()
        at = datetime.fromtimestamp(done["at"], timezone.utc).isoformat()
        return {"action": "none", "reason": "the engine answers again", "alert": {
            "id": f"docker-{since}", "service": "docker", "kind": "container", "stage": "restarted", "since": since,
            "updated_at": at, "restarted": True, "restarted_at": at, "restarted_by": "watchdog", "capture": False,
            "restart_offer": False,
            "reason": f"Docker stopped answering at {clock(done['since'])} and was restarted; live data between "
                      f"{clock(done['since'])} and {clock(done['at'])} was not recorded"}}
    if resting:
        return {"action": "none", "reason": "the stack rests for the night"}
    down = mine.setdefault("down_since", now)
    if busy:
        return {"action": "none", "reason": busy}
    if (mutex or mutex_busy)(COMPACT_MUTEX):
        return {"action": "none", "reason": "a disk compact is running"}
    if now - down < ENGINE_SILENT_RESTART_S:
        return {"action": "none", "reason": f"silent since {clock(down)}: restarted after "
                                            f"{ENGINE_SILENT_RESTART_S // 60} minutes"}
    if recent and now - recent[-1] < ENGINE_SILENT_RESTART_S + ENGINE_WAIT_MINUTES * 60:
        return {"action": "none", "reason": f"restart started at {clock(recent[-1])}: waiting for the engine"}
    if len(recent) >= ENGINE_RESTART_MAX:
        if mine.get("gave_up"):
            return {"action": "none", "reason": "already restarted the allowed times: waiting for the owner"}
        mine["gave_up"] = True
        line = (f"Docker is still not answering after {len(recent)} automatic restarts (down since {clock(down)}). "
                "Restart the PC, then run scripts\\mm.ps1 start.")
        action = "gave-up"
    else:
        mine["restarts"] = recent + [now]
        line = (f"Docker stopped answering at {clock(down)}. Restarting it now; the app is back in a few minutes. "
                "Until then there are no alerts: check open positions in Kite.")
        action = "restart"
        launch(engine_restart_argv())
    launch(popup_argv(line))
    log_row(state_dir, {"at": when.isoformat(), "event": f"engine_{action}", "reason": line})
    return {"action": action, "reason": line,
            "incident": {"service": "docker", "action": "report", "reason": line}}


def restart_engine(host, *, state_dir: Path = STATE_DIR) -> int:
    """Kill a frozen Docker Desktop and its VM, then the normal start (which opens Docker Desktop through explorer)."""
    for name in ENGINE_PROCESSES:
        host.run(["taskkill.exe", "/F", "/IM", name], timeout=60)
    host.run(["wsl.exe", "--shutdown"], timeout=180)
    host.sleep(10)
    code, _ = host.run(START_ARGV, timeout=1200)
    log_row(state_dir, {"at": host.now().isoformat(), "event": "engine_restart_done", "exit": code})
    return code


class _LoggedHost:
    """The host, with every line `mm start` says also appended to <state>/mm-start.log (the watchdog starts it hidden:
    before 11 Nov its output went nowhere)."""

    def __init__(self, host, path: Path):
        self._host, self._path = host, path

    def __getattr__(self, name):
        return getattr(self._host, name)

    def say(self, line: str) -> None:
        self._host.say(line)
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if self._path.is_file() and self._path.stat().st_size > START_LOG_MAX_BYTES:
                keep = self._path.read_bytes()[-(START_LOG_MAX_BYTES // 2):]
                self._path.write_bytes(keep[keep.find(b"\n") + 1:])
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(f"{self._host.now().isoformat(timespec='seconds')} {line}\n")
        except OSError:
            pass   # the log is advice; it never stops a start


# ── T-3804 (owner 17 Nov 2026): the WSL VM's size follows the part of the day ───────────────────────────────────────
# "wsl should be restarted with less power for market hours so we have memory and cpu and ram for us as well". Two sizes
# in deploy/ops.conf (WSL_VM_SESSION_* for the session, WSL_VM_NIGHT_* for the night). The session part is the one hold
# rule's MORNING_START to FREEZE_END of a session day (an unverified day counts as one: the live services keep their
# room); everything else, a weekend or holiday included, is the night. Opt-in per machine: only where the user
# environment says MM_WSL_VM_SWITCH=1 (the owner's PC).
#
# The switch happens only with the whole stack already at rest, at two moments: the morning start (do_start, before
# anything starts) and the night rest (_rest, after the whole after-close chain, before the nightly suite). It never
# stops a container itself, so it never ends a running job or the collector (review 17 Nov: a switch after the
# collector's rest would have killed the chain's jobs). The after-close chain's heavy jobs therefore run on the session
# size; their heavy profile is held (OFF_IDLE) until the night size is there.
#
# Refused (one plain vm_size row, tried again at the next moment; never an incident) inside the session window or when it
# begins within WSL_VM_SWITCH_MINUTES, under a deploy (the deploy lock), the Run-Docker lock (a deploy, the nightly
# snapshot), the external-copy lock (Copy-BackupToDrive, Mirror-Archive, Compact-Disks), with any container running, or
# with a test, gate, study or AI-training process in WSL (Compact-Disks.ps1's own list). The restart is the proven one
# (Compact-Disks.ps1): `wsl --shutdown`, `docker desktop stop`, `docker desktop start`, the engine answers and `docker
# info` shows the wanted size, all inside WSL_VM_SWITCH_MINUTES (every step's timeout counts down to that deadline, which
# is before the session window). A failure puts the earlier .wslconfig back and says which size is in force; the
# watchdog raises one incident for a failure and one when the VM is at the wrong size inside the session window.
VM_SIZE_EVENT = "vm_size"
VM_SIZE_SLACK_MB = 1024          # the kernel shows a little less than .wslconfig memory= (12 GB showed ~11.7 GB)
VM_SIZE_OVER_MB = 512            # ... and never more than this above it
VM_NOTE_PREFIX = "# MarketMind vm-size"
VM_SWITCH_MINUTES = 10           # deploy/ops.conf WSL_VM_SWITCH_MINUTES when unset: the worst case of the whole switch
VM_STEP_MAX_S = 300              # one step of the restart never waits longer than this (and never past the deadline)
VM_CHECK_EVERY_S = 30 * 60       # the watchdog reads the VM size in the session window at most this often
VM_DISTRO = "Ubuntu-22.04"
# deploy/docker/Compact-Disks.ps1's list: a gate, the nightly suite, a study or an AI training / scoring run in WSL
WSL_BUSY_PATTERN = "[r]un-gate.sh|[p]ytest|[v]itest|[p]laywright|[b]acktest.tools|[l]ora-venv|[a]iad.intelligence"
RUN_DOCKER_MUTEX = r"Global\MarketMind-RunDocker"          # RunDockerLock.ps1: a deploy, the nightly snapshot
EXTERNAL_COPY_MUTEX = r"Global\MarketMind-ExternalCopy"    # RunDockerLock.ps1: external copies and Compact-Disks
NIGHTLY_SNAPSHOT_MUTEX = r"Global\MarketMind-NightlySnapshot"   # Nightly-Snapshot.ps1, its whole run
COMPACT_MUTEX = r"Global\MarketMind-CompactDisks"               # Compact-Disks.ps1, while it has Docker stopped
_WSL2_HEAD = re.compile(r"^\s*\[wsl2\]\s*(#.*)?$", re.I)


def vm_switch_on(env=None) -> bool:
    """Opt-in (review 17 Nov 2026): only a machine whose environment sets MM_WSL_VM_SWITCH=1 switches its WSL size."""
    return str((os.environ if env is None else env).get("MM_WSL_VM_SWITCH", "")).strip() == "1"


def user_env_value(name: str) -> str | None:   # pragma: no cover - the Windows registry; vm_switch_line is tested
    """The value of ``name`` in the Windows user environment (HKCU\\Environment, where SetEnvironmentVariable 'User'
    writes), None when unset or off Windows."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            return str(winreg.QueryValueEx(key, name)[0])
    except (ImportError, OSError):
        return None


def vm_switch_line(env=None, user_value=user_env_value) -> str:
    """One line for the start / rest log (review N3): is switching on in THIS process and where the value came from, so
    the lead can see that the scheduled watchdog really has it."""
    here = str((os.environ if env is None else env).get("MM_WSL_VM_SWITCH", "")).strip()
    saved = user_value("MM_WSL_VM_SWITCH")
    source = (f"the user environment has MM_WSL_VM_SWITCH={saved}" if saved is not None
              else "the user environment does not set MM_WSL_VM_SWITCH")
    state = "ON" if here == "1" else "OFF"
    seen = f"this process sees MM_WSL_VM_SWITCH={here}" if here else "this process does not see MM_WSL_VM_SWITCH"
    stale = (" (a process started before the variable was set: restart the watchdog task)"
             if saved is not None and saved.strip() != here else "")
    return f"WSL size switching {state}: {seen}; {source}{stale}"


def wslconfig_path() -> Path:
    return Path(os.environ.get("USERPROFILE") or Path.home()) / ".wslconfig"


def vm_sizes(conf: dict) -> dict | None:
    """{"session": {"memory_mb", "cpus"}, "night": {...}} from deploy/ops.conf, or None when a value is missing or not
    a whole number (then nothing is switched)."""
    out = {}
    for part, prefix in (("session", "WSL_VM_SESSION"), ("night", "WSL_VM_NIGHT")):
        try:
            mb, cpus = int(str(conf.get(f"{prefix}_MEMORY_MB") or "").strip()), int(str(conf.get(f"{prefix}_CPUS") or "").strip())
        except ValueError:
            return None
        if mb < 1024 or cpus < 1:
            return None
        out[part] = {"memory_mb": mb, "cpus": cpus}
    return out


def vm_part(now: datetime, conf: dict, schedule) -> dict:
    """Which size the part of the day at ``now`` wants, from the one session owner (core/shared/session.py through
    scripts/mm_policy.py; no clock rule here): {"part": "session"|"night", "freeze": inside the session window (FREEZE_
    START-FREEZE_END), "soon": the window begins within WSL_VM_SWITCH_MINUTES, "day", "session": a session day}."""
    lead = _conf_minutes(conf, "WSL_VM_SWITCH_MINUTES", VM_SWITCH_MINUTES)
    freeze = POLICY.freeze_at(now, conf, schedule=schedule)
    soon = POLICY.freeze_at(now + timedelta(minutes=lead), conf, schedule=schedule)
    day = POLICY.hold_at(now, conf.get("MORNING_START") or None, conf.get("FREEZE_END") or None, conf, schedule=schedule)
    return {"part": "session" if day.get("held") else "night", "freeze": bool(freeze.get("held")),
            "soon": bool(soon.get("held")) and not freeze.get("held"), "day": day.get("day"),
            "session": bool(day.get("session")), "window": f"{freeze.get('start')}-{freeze.get('end')}"}


def vm_refusal(part: dict, lead: int) -> str:
    """'' when a WSL restart may start now, else why not (the hard rule: never inside the session window, and the whole
    switch, WSL_VM_SWITCH_MINUTES at worst, must end before it)."""
    if part["freeze"]:
        return f"inside the session window of {part['day']} ({part['window']} IST): never a WSL restart (no override)"
    if part["soon"]:
        return (f"the session window of {part['day']} ({part['window']} IST) begins within {lead} min, the longest a "
                "switch may take (deploy/ops.conf WSL_VM_SWITCH_MINUTES): no WSL restart")
    return ""


def parse_docker_info(text: str) -> tuple[float, int] | None:
    """`docker info --format "{{.MemTotal}} {{.NCPU}}"` -> (VM memory MB, CPUs); None when unreadable. Pure."""
    parts = str(text or "").split()
    try:
        return int(parts[0]) / (1024 * 1024), int(parts[1])
    except (IndexError, ValueError):
        return None


def vm_size_now(host, timeout: float = 60) -> tuple[float, int] | None:
    code, out = host.run(["docker", "info", "--format", "{{.MemTotal}} {{.NCPU}}"], timeout=max(1, timeout))
    return parse_docker_info(out) if code == 0 else None


def size_matches(have: tuple[float, int] | None, want: dict) -> bool:
    if have is None:
        return False
    mb, cpus = have
    return cpus == want["cpus"] and want["memory_mb"] - VM_SIZE_SLACK_MB <= mb <= want["memory_mb"] + VM_SIZE_OVER_MB


def _size_text(mb: float, cpus: int) -> str:
    return f"{mb / 1024:.1f} GB / {cpus} CPUs"


def _wsl_memory(mb: int) -> str:
    return f"{mb // 1024}GB" if mb % 1024 == 0 else f"{mb}MB"


def wslconfig_set_size(text: str, memory_mb: int, cpus: int, note: str) -> str:
    """``text`` with [wsl2] memory= and processors= set (added when missing) and one dated comment line under the
    header (an earlier one of ours is replaced, never piled up). Every other line, comment and section stays as it was;
    the line ending of the file is kept; a header with a trailing comment (`[wsl2]  # ...`) is the header. Pure."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    head = next((i for i, line in enumerate(lines) if _WSL2_HEAD.match(line)), None)
    if head is None:
        lines = ["[wsl2]", ""] + lines
        head = 0
    end = next((i for i in range(head + 1, len(lines)) if lines[i].strip().startswith("[")), len(lines))
    want = {"memory": _wsl_memory(memory_mb), "processors": str(cpus)}
    body, seen = [], set()
    for line in lines[head + 1:end]:
        if line.strip().startswith(VM_NOTE_PREFIX):
            continue
        key = re.match(r"^\s*(memory|processors)\s*=", line, re.I)
        if key:
            seen.add(key.group(1).lower())
            body.append(f"{key.group(1).lower()}={want[key.group(1).lower()]}")
        else:
            body.append(line)
    tail = len(body)
    while tail and not body[tail - 1].strip():
        tail -= 1
    body[tail:tail] = [f"{k}={v}" for k, v in want.items() if k not in seen]
    return nl.join(lines[:head + 1] + [f"{VM_NOTE_PREFIX} {note}"] + body + lines[end:]) + nl


def _read_config(path: Path) -> tuple[bytes, str, str]:
    """(raw bytes, text, encoding) of .wslconfig; a missing file is empty UTF-8. UTF-16 (Notepad) stays UTF-16."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return b"", "", "utf-8"
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig" if raw[:3] == b"\xef\xbb\xbf" else "utf-8"
    return raw, raw.decode(encoding), encoding


def write_config_atomic(path: Path, data: bytes) -> None:
    """A temp file beside it, then os.replace: .wslconfig is the old or the new file, never half of one."""
    tmp = path.with_name(f"{path.name}.mm-tmp-{os.getpid()}")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def keep_first_backup(path: Path, raw: bytes, stamp: str) -> Path | None:
    """The owner's .wslconfig as it was before the first switch, kept forever as .wslconfig.mm-backup-<date>; never
    overwritten (a later switch finds it and writes none)."""
    if not raw or any(path.parent.glob(f"{path.name}.mm-backup-*")):
        return None
    first = path.with_name(f"{path.name}.mm-backup-{stamp}")
    first.write_bytes(raw)
    return first


def mutex_busy(name: str) -> bool | None:   # pragma: no cover - a Windows kernel object; machine_busy is tested
    """Is the named mutex held by someone now (RunDockerLock.ps1's locks)? Asked without keeping it: opened if it exists,
    tried with a zero wait and released at once. None off Windows."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenMutexW.restype = wintypes.HANDLE
    k32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    handle = k32.OpenMutexW(0x00100000 | 0x0001, False, name)   # SYNCHRONIZE | MUTEX_MODIFY_STATE
    if not handle:
        return ctypes.get_last_error() == 5   # access denied: it exists (another user's process); else: not there
    try:
        got = k32.WaitForSingleObject(handle, 0)
        if got in (0, 0x80):   # WAIT_OBJECT_0 / WAIT_ABANDONED: nobody holds it now
            k32.ReleaseMutex(handle)
            return False
        return True
    finally:
        k32.CloseHandle(handle)


@contextmanager
def held_mutex(name: str):   # pragma: no cover - a Windows kernel object
    """Hold the named mutex for the block; yields False when someone else holds it. Off Windows: yields True."""
    if os.name != "nt":
        yield True
        return
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k32.ReleaseMutex.argtypes = k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = k32.CreateMutexW(None, False, name)
    got = bool(handle) and k32.WaitForSingleObject(handle, 0) in (0, 0x80)
    try:
        yield got
    finally:
        if got:
            k32.ReleaseMutex(handle)
        if handle:
            k32.CloseHandle(handle)


def machine_busy(host, *, mutex=mutex_busy, containers: bool = True) -> str:
    """'' when nothing a WSL restart would cut is running, else why not: Compact-Disks.ps1's refusals (the Run-Docker
    lock, the external-copy lock, any running container, a test / gate / study / AI-training process in WSL).
    ``containers=False`` (``align_refusal``, before do_align stops the stack itself): the containers are not asked."""
    for name, why in ((RUN_DOCKER_MUTEX, "a deploy or the nightly snapshot is running (Run-Docker lock)"),
                      (EXTERNAL_COPY_MUTEX, "a copy to the external drive or a disk compact is running (external-copy lock)"),
                      (NIGHTLY_SNAPSHOT_MUTEX, "the nightly snapshot is still running"),
                      (COMPACT_MUTEX, "a disk compact is running")):
        if mutex(name):
            return why
    code, out = host.run(["docker", "ps", "--format", "{{.Names}}"], timeout=60) if containers else (0, "")
    if code != 0:
        return "Docker did not list its containers"
    names = sorted(set(out.split()))
    if names:   # review N2: named, so a local copy, an agent's stack or an on-demand ai container is seen
        return (f"{len(names)} container(s) still run ({', '.join(names[:8])}{', ...' if len(names) > 8 else ''}): the "
                "size switches only with the whole stack at rest (it never stops a running job or the collector)")
    code, out = host.run(["wsl.exe", "-d", VM_DISTRO, "-u", "root", "--", "bash", "-c",
                          f"pgrep -fc '{WSL_BUSY_PATTERN}'"], timeout=60)
    count = (out.strip().splitlines() or [""])[-1].strip()
    if not count.isdigit():
        return "the check for test and study processes in WSL did not answer"
    if int(count):
        return f"{count} test, gate, study or AI-training process(es) run in WSL"
    return ""


def vm_restart(host, *, path: Path, want: dict, note: str, stamp: str, state_dir: Path, deadline: datetime,
               have: tuple[float, int], desktop_app=docker_desktop_app, poll_seconds: float = 15) -> tuple[bool, str]:
    """Write the size to .wslconfig (atomically; the first backup kept), restart WSL and Docker Desktop the proven way,
    wait for the engine and check `docker info`, every step bounded by ``deadline``. (switched, plain line). On a
    failure the earlier .wslconfig is put back and the line says which size is in force."""
    before = _size_text(*have)
    try:
        raw, text, encoding = _read_config(path)
        keep_first_backup(path, raw, stamp)
        write_config_atomic(path, wslconfig_set_size(text, want["memory_mb"], want["cpus"], note).encode(encoding))
    except (OSError, UnicodeError) as exc:
        return False, (f".wslconfig could not be written ({type(exc).__name__}): nothing was restarted; the VM keeps "
                       f"{before} and .wslconfig is as it was")

    def left() -> float:
        return (deadline - host.now()).total_seconds()

    def undo(why: str, in_force: str) -> tuple[bool, str]:
        try:
            if raw:
                write_config_atomic(path, raw)
            else:
                path.unlink(missing_ok=True)
        except OSError as exc:
            return False, f"{why}; the earlier .wslconfig could not be put back ({type(exc).__name__}): see .wslconfig.mm-backup-*"
        return False, f"{why}. {in_force}"
    until = deadline.astimezone(POLICY.session_module().IST).strftime("%H:%M IST")
    code, out = host.run(["wsl.exe", "--shutdown"], timeout=max(1, min(VM_STEP_MAX_S, left())))
    if code != 0:
        return undo(f"wsl --shutdown failed (exit {code}: {error_line(out)})",
                    f"WSL was not restarted: the VM keeps {before}; .wslconfig is back as it was")
    # Docker Desktop restarts itself after a WSL shutdown and then errors on its held disk (6 Nov): quit it, start it again
    host.run(["docker", "desktop", "stop"], timeout=max(1, min(VM_STEP_MAX_S, left())))
    ok, line = ensure_engine(host, state_dir=state_dir, wait_minutes=max(0.0, left() / 60), poll_seconds=poll_seconds,
                             app=desktop_app)
    if not ok:
        return undo(f"the Docker engine did not answer by {until} (the switch's deadline)",
                    "Which size is in force is unknown until Docker answers; .wslconfig is back as it was, so a VM that "
                    f"boots from now on gets the earlier size ({before})")
    now_size = vm_size_now(host, timeout=max(1, min(60, left())))
    if not size_matches(now_size, want):
        shown = _size_text(*now_size) if now_size else "an unknown size"
        return undo(f"after the restart Docker shows {shown}, not {_size_text(want['memory_mb'], want['cpus'])}",
                    f"The VM runs at {shown} now; .wslconfig is back as it was ({before}), which applies from the next "
                    "WSL restart")
    return True, f"WSL and Docker restarted: {_size_text(*now_size)}"


def _set_flag(flag: Path, text: str) -> None:
    try:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.write_text(text, encoding="utf-8")
    except OSError:
        pass   # the deploy lock alone already keeps the watchdog from starting anything


def do_vm_size(host, *, conf: dict | None = None, schedule=POLICY.READ, state_dir: Path = STATE_DIR,
               smoke_dir: Path = SMOKE_DIR, wslconfig: Path | None = None, locker=None, by: str = "mm vm-size",
               desktop_app=docker_desktop_app, poll_seconds: float = 15, quiet_unknown: bool = False,
               mutex=mutex_busy, env=None, for_part: str | None = None) -> int:
    """Bring the WSL VM to the size of the part of the day now, with the stack at rest (it never stops a container).
    0 = at that size (switched or already) or switching is off here, 1 = the switch failed after it began, 2 = nothing
    changed (refused, or the size is unknown). Every outcome but "already" / "off" is one vm_size rest-log row.
    ``for_part`` (T-3804, 19 Nov 2026): the size a stack started now needs ("session" before a session morning:
    ``vm_wake_part``, ``do_align``) instead of the part of the day at this minute; the hard rule is asked as always."""
    if not vm_switch_on(env):
        host.say(vm_switch_line(env) + ": the WSL size is not switched here")
        return 0
    conf = POLICY.load_conf() if conf is None else conf
    sched = POLICY.session_reader(conf) if schedule is POLICY.READ else schedule
    sizes = vm_sizes(conf)
    part = vm_part(host.now(), conf, sched)
    if for_part in ("session", "night"):
        part = {**part, "part": for_part}

    def row(result: str, reason: str, **extra) -> None:
        log_row(state_dir, {"at": host.now().isoformat(), "event": VM_SIZE_EVENT, "session": part["day"],
                            "part": part["part"], "result": result, "by": by, "reason": reason[:400], **extra})
    if sizes is None:
        row("refused", "deploy/ops.conf WSL_VM_SESSION_* / WSL_VM_NIGHT_* is missing or not a whole number")
        return 2
    want = sizes[part["part"]]
    target = _size_text(want["memory_mb"], want["cpus"])
    have = vm_size_now(host)
    if size_matches(have, want):
        host.say(f"WSL size: already the {part['part']} size ({_size_text(*have)})")
        return 0
    lead = _conf_minutes(conf, "WSL_VM_SWITCH_MINUTES", VM_SWITCH_MINUTES)
    shown = _size_text(*have) if have else "unknown"

    host.say(vm_switch_line(env))   # review N3: the start / rest log says whether switching is on, and from where

    def refuse(why: str) -> int:
        host.say(f"WSL size: {shown}, the {part['part']} size is {target}, not switched: {why}; tried again at the next "
                 "morning start or night rest")
        row("refused", why, have=shown, want=target)
        return 2
    refused = vm_refusal(part, lead)
    if refused:
        return refuse(refused)
    if have is None:
        host.say("WSL size: Docker does not report the VM size (docker info): nothing changed")
        if not quiet_unknown:
            row("refused", "docker info did not report the VM size: nothing changed", want=target)
        return 2
    try:
        lock = (locker or acquire_deploy_lock)(smoke_dir, "vm-size", part["part"])
    except DeployLockBusy as busy:
        return refuse(f"a deploy or the rest holds the deploy lock ({busy})")
    flag = state_dir / "maintenance"   # the watchdog heals and reports nothing while Docker restarts
    try:
        busy = machine_busy(host, mutex=mutex)
        if busy:
            return refuse(busy)
        late = vm_refusal(vm_part(host.now(), conf, sched), lead)   # the checks took time: the hard rule again, last
        if late:
            return refuse(f"{late} (checked again just before the restart)")
        _set_flag(flag, f"vm-size {part['part']}")
        local = host.now().astimezone(POLICY.session_module().IST)
        note = (f"{local:%d %b %Y %H:%M} IST: {part['part']} size {_wsl_memory(want['memory_mb'])} / {want['cpus']} CPUs "
                f"(deploy/ops.conf WSL_VM_{part['part'].upper()}_*, T-3804; set by {by})")
        host.say(f"WSL size: {shown} -> the {part['part']} size {target} (restarting WSL and Docker, at most {lead} min)")
        with held_mutex(RUN_DOCKER_MUTEX) as mine:   # held, not only asked: no snapshot or cleanup starts meanwhile
            if not mine:
                return refuse("a deploy, the nightly snapshot or the daily cleanup began (Run-Docker lock)")
            ok, line = vm_restart(host, path=wslconfig or wslconfig_path(), want=want, note=note, stamp=f"{local:%Y%m%d}",
                                  state_dir=state_dir, deadline=host.now() + timedelta(minutes=lead), have=have,
                                  desktop_app=desktop_app, poll_seconds=poll_seconds)
    finally:
        try:
            flag.unlink(missing_ok=True)
        except OSError:
            pass
        lock.close()
    row("switched" if ok else "failed", line, have=shown, want=target)
    host.say(f"WSL size: {'switched' if ok else 'NOT switched'}: {line}")
    return 0 if ok else 1


def vm_expected(now: datetime, conf: dict, schedule, rest: dict | None) -> dict | None:
    """The size the VM should have at ``now`` ({"part", "memory_mb", "cpus"}), for the watchdog's size warning: the part
    of the day, except that after the close of a session day the session size stays until the night rest of that
    session (the night switch happens there). None when ops.conf has no sizes."""
    sizes = vm_sizes(conf)
    if sizes is None:
        return None
    part = vm_part(now, conf, schedule)["part"]
    if part == "night":
        session = newest_closed_session(now, schedule)
        ms = POLICY.session_module()
        if (session is not None and ms is not None and session == now.astimezone(ms.IST).date()
                and str((rest or {}).get("rested_session") or "") < session.isoformat()):
            part = "session"
        elif vm_wake_part(now, conf, schedule) == "session":
            # 19 Nov 2026: the night's last rest time is over. A stack a deploy started since then is already on the
            # session size (no warning for it); from the watchdog's own minutes before the morning start on, the
            # session size is the one expected.
            window = align_window(now, conf, schedule)
            if window is not None and now >= window["opens"]:
                part = "session"
            else:
                return {"part": part, **sizes[part], "also_mb": sizes["session"]["memory_mb"]}
    return {"part": part, **sizes[part]}


# ── T-3804 reopened (live check 19 Nov 2026: 20 CPUs / 21.5 GiB at 08:54 on a trading morning, no vm_size row since
# 17 Nov). Root cause: the session size was applied only inside `mm start`, and the watchdog launches `mm start` only
# when a tier-1 service is missing at MORNING_START. On 18 and 19 Nov a night release (app + collector deploys onto the
# resting stack) had the whole stack up before 08:00, so no start ran and the VM kept the night size of the 17 Nov rest
# all session. Two moments now size the VM for the coming session, both outside the session window and both through
# the one switch (do_vm_size: its hard rule, its deadline and its busy checks are unchanged):
#
# * a deploy that wakes the RESTING stack (`scripts\mm.ps1 deploy` -> `vm-size --wake`; the stack is still at rest,
#   nothing is stopped) once the night's last rest time is over (``rest_latest``: no rest can follow before the
#   session, so the stack this deploy starts is the session's stack): ``vm_wake_part``;
# * the watchdog's ``align_step``: a stack that is up on another size shortly before the morning start (woken earlier in
#   the night, when the night size was still right for the heavy jobs) is stopped, sized and started again by
#   ``do_align`` (`scripts\mm.ps1 vm-align`): the night rest's own stop (Run-Docker down, both projects), then the
#   morning start (do_start). Only between ``align_window`` "opens" and "closes" (before MORNING_START, so the collector
#   is back before the session window as on any morning), once per morning, never with a deploy, a rebuild, a job, a
#   snapshot, an external copy or a test run going. A refusal is one plain vm_align row, and the watchdog's warning
#   says what was tried and who acts next (``vm_advice``): nothing ever restarts inside the session window.
VM_ALIGN_EVENT = "vm_align"
ALIGN_HEAD_MINUTES = 5           # the stop of the stack before the switch (the night rest's stop takes under 2 min)
ALIGN_ARGV = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "mm.ps1"),
              "vm-align"]


def align_window(now: datetime, conf: dict, schedule) -> dict | None:
    """The session morning ahead of ``now`` and when a running stack may be stopped and started again for its size:
    {"day", "start" (the morning start's clock), "begins", "opens" (the watchdog: WSL_VM_SWITCH_MINUTES +
    ALIGN_HEAD_MINUTES before it), "by_hand" (`mm vm-align` by hand: from the night's last rest time on), "closes"
    (WSL_VM_SWITCH_MINUTES before it: the switch's worst case ends about when a normal morning start begins)}. None
    when no session morning is ahead. Every time is a schedule anchor of deploy/ops.conf; no clock rule of its own."""
    found = next_morning_start(now, conf, schedule)
    if found is None:
        return None
    day, clock, begins = found
    lead = _conf_minutes(conf, "WSL_VM_SWITCH_MINUTES", VM_SWITCH_MINUTES)
    opens = begins - timedelta(minutes=lead + ALIGN_HEAD_MINUTES)
    return {"day": day.isoformat(), "start": clock, "begins": begins, "opens": opens,
            "by_hand": min(rest_latest(now, conf, schedule) or opens, opens), "closes": begins - timedelta(minutes=lead)}


def vm_wake_part(now: datetime, conf: dict, schedule) -> str:
    """The size a stack STARTED at ``now`` needs: "session" inside the session part of the day and, before a session
    morning, from the night's last rest time on (``align_window`` "by_hand"): no night rest can follow, so what starts
    now runs into the session. Else "night"."""
    part = vm_part(now, conf, schedule)["part"]
    window = align_window(now, conf, schedule) if part == "night" else None
    return "session" if window is not None and now >= window["by_hand"] else part


def _clock(when: datetime) -> str:
    return f"{when.astimezone(POLICY.session_module().IST):%H:%M}"


def jobs_running(top_text: str) -> list[str]:
    """`docker top <jobs> -eo pid,args` -> the job modules running in the jobs container beside its loop. Pure."""
    found: list[str] = []
    for line in str(top_text or "").splitlines()[1:]:
        words = line.split()
        for i in range(1, len(words) - 1):
            if words[i] == "-m" and words[i + 1] != "jobs.loop" and words[i + 1] not in found:
                found.append(words[i + 1])
    return found


def align_refusal(host, *, mutex=mutex_busy) -> str:
    """'' when nothing a stop of the stack and a WSL restart would cut is going, else why not: the switch's own busy
    checks (but for the containers do_align stops itself), a container outside the production stack, a job running
    in the jobs container, a backtest rebuild (its own progress, as the night rest reads it; an unreadable state
    refuses too)."""
    busy = machine_busy(host, mutex=mutex, containers=False)
    if busy:
        return busy
    code, out = host.run(["docker", "ps", "--format", "{{.Names}}"], timeout=60)
    if code != 0:
        return "Docker did not list its containers"
    names = set(out.split())
    other = sorted(names - {f"{PROJECT}-{s['name']}" for s in SERVICES})
    if other:   # a local copy or an agent's stack: never stopped here, and the switch needs every container at rest
        return (f"{len(other)} container(s) outside the production stack run ({', '.join(other[:8])}): the size "
                "switches only with every container at rest")
    if JOBS_CONTAINER in names:
        code, top = host.run(["docker", "top", JOBS_CONTAINER, "-eo", "pid,args"], timeout=20)
        if code != 0:
            return "the jobs container did not list its processes"
        running = jobs_running(top)
        if running:
            return f"a job is running in the jobs container ({', '.join(running[:4])})"
    if f"{PROJECT}-web" in names:
        rebuild = rebuild_status(*host.http(REBUILD_STATUS_URL, 15))
        if rebuild["state"] != "none":
            return rebuild["line"]
    return ""


def do_align(host, *, state_dir: Path = STATE_DIR, conf: dict | None = None, schedule=POLICY.READ,
             smoke_dir: Path = SMOKE_DIR, wslconfig: Path | None = None, locker=None, mutex=mutex_busy,
             by: str = "mm vm-align", env=None, **start_kw) -> int:
    """Before a session morning: stop a stack that runs on another size (the night rest's stop), then the morning start
    (``do_start``: the session size with the stack at rest, then everything up as the desired-stack record says).
    Only between ``align_window`` "by_hand" and "closes" and with nothing going (``align_refusal``); a refusal changes
    nothing. 0 = the stack is up on the session size (or was already, or switching is off here), 2 = refused, else the
    morning start's own exit code (the stack is started on the size it has; the watchdog's start rules follow)."""
    if not vm_switch_on(env):
        host.say(vm_switch_line(env) + ": the WSL size is not switched here")
        return 0
    conf = POLICY.load_conf() if conf is None else conf
    sched = POLICY.session_reader(conf) if schedule is POLICY.READ else schedule
    sizes = vm_sizes(conf)
    now = host.now()
    window = align_window(now, conf, sched)

    def row(result: str, reason: str, **extra) -> None:
        log_row(state_dir, {"at": host.now().isoformat(), "event": VM_ALIGN_EVENT, "result": result, "by": by,
                            "session": (window or {}).get("day"), "reason": reason[:400], **extra})

    def refuse(why: str) -> int:
        host.say(f"WSL size before the morning: nothing stopped, nothing switched: {why}")
        row("refused", why)
        return 2
    if sizes is None:
        return refuse("deploy/ops.conf WSL_VM_SESSION_* / WSL_VM_NIGHT_* is missing or not a whole number")
    if window is None:
        return refuse("no session morning is ahead in the session schedule (core/shared/session.py)")
    if not window["by_hand"] <= now < window["closes"]:
        return refuse(f"only between {_clock(window['by_hand'])} and {_clock(window['closes'])} IST before the morning "
                      f"start of {window['day']} ({window['start']} IST): a running stack is never stopped for its "
                      "size at another time")
    if read_marker(state_dir, RESTING_FILE):
        host.say("WSL size before the morning: the stack rests, the morning start sets the size")
        return 0
    want = sizes["session"]
    have = vm_size_now(host)
    if size_matches(have, want):
        host.say(f"WSL size before the morning: already the session size ({_size_text(*have)})")
        return 0
    if have is None:
        return refuse("docker info did not report the VM size")
    try:
        lock = (locker or acquire_deploy_lock)(smoke_dir, "vm-align", window["day"])
    except DeployLockBusy as busy:
        return refuse(f"a deploy or the rest holds the deploy lock ({busy})")
    session = newest_closed_session(now, sched)
    try:
        busy = align_refusal(host, mutex=mutex)
        if busy:
            return refuse(busy)
        if not host.now() < window["closes"]:   # the checks took time
            return refuse(f"the checks ended after {_clock(window['closes'])} IST: too close to the morning start")
        host.say(f"WSL size before the morning of {window['day']}: {_size_text(*have)}, the session size is "
                 f"{_size_text(want['memory_mb'], want['cpus'])}: stopping the stack, then the morning start")
        write_marker(state_dir, RESTING_FILE, {"session": session.isoformat() if session else window["day"],
                                               "since": host.now().isoformat(), "by": by})
        code, out = host.run(run_docker("down"))
        if code != 0:
            clear_marker(state_dir, RESTING_FILE)   # the watchdog must see and report what still runs
            row("failed", f"the stack did not stop (Run-Docker exit {code}: {error_line(out)}): nothing switched")
            host.say(f"stack stop FAILED (Run-Docker exit {code}); nothing switched")
            return 1
    finally:
        lock.close()
    row("stopped", "the stack is stopped for the session size: the morning start follows", have=_size_text(*have),
        want=_size_text(want["memory_mb"], want["cpus"]))
    return do_start(host, state_dir=state_dir, wait_login=False, session=session.isoformat() if session else None,
                    smoke_dir=smoke_dir, conf=conf, schedule=sched, wslconfig=wslconfig, mutex=mutex,
                    vm_for="session", vm_by=by, **start_kw)


def do_wake_size(host, *, state_dir: Path = STATE_DIR, conf: dict | None = None, schedule=POLICY.READ,
                 smoke_dir: Path = SMOKE_DIR, wslconfig: Path | None = None, mutex=mutex_busy, env=None,
                 desktop_app=docker_desktop_app, poll_seconds: float = 15,
                 engine_wait_minutes: float = ENGINE_WAIT_MINUTES) -> int:
    """A deploy is about to start the RESTING stack (`scripts\\mm.ps1 deploy`, which holds the deploy lock): bring the VM
    to the size that stack needs (``vm_wake_part``) while everything is still at rest. Nothing is stopped; every
    refusal of the switch stands (the session window, a snapshot, a copy, a running container, a test run).
    0 = the deploy goes on (on the wanted size, or on the size the VM has), 1 = a switch failed and Docker's engine
    does not answer: the deploy must not start."""
    if not vm_switch_on(env):
        return 0
    if not read_marker(state_dir, RESTING_FILE):
        host.say("WSL size: the stack is not at rest, nothing switched")
        return 0
    conf = POLICY.load_conf() if conf is None else conf
    sched = POLICY.session_reader(conf) if schedule is POLICY.READ else schedule
    code = do_vm_size(host, conf=conf, schedule=sched, state_dir=state_dir, smoke_dir=smoke_dir, wslconfig=wslconfig,
                      locker=lambda *a, **k: _NoLock(), by="mm deploy (resting stack)", desktop_app=desktop_app,
                      poll_seconds=poll_seconds, quiet_unknown=True, mutex=mutex, env=env,
                      for_part=vm_wake_part(host.now(), conf, sched))
    if code != 1:
        return 0
    ok, line = ensure_engine(host, state_dir=state_dir, wait_minutes=engine_wait_minutes, poll_seconds=poll_seconds,
                             app=desktop_app)
    if not ok:
        host.say(f"WSL size: the switch failed and Docker is not answering: {line}")
    return 0 if ok else 1


def align_step(state: dict, new_state: dict, conf: dict, now: float, *, schedule, have_fn, resting: bool, busy: str,
               launch, state_dir: Path = STATE_DIR, dry_run: bool, env=None) -> dict:
    """The watchdog's part (every run): once per session morning, inside ``align_window`` "opens"-"closes", start
    `mm vm-align` when the stack is up on another size than the session's. ``busy``: '' or why nothing may start now
    (a deploy, the maintenance flag, Docker not answering): one plain vm_align row, tried again on the next run while
    the window is open. The launch counts as the morning's start attempt (``start_step``'s record): the 08:00 start
    waits for it and takes over, with its own back-off, when it did not bring the stack up."""
    mine = dict(state.get("vm_align") or {})
    new_state["vm_align"] = mine

    def no(why: str) -> dict:
        return {"action": "none", "reason": why}
    sizes = vm_sizes(conf)
    if not vm_switch_on(env) or sizes is None:
        return no("not switched on this machine (MM_WSL_VM_SWITCH=1) or deploy/ops.conf has no sizes")
    when = datetime.fromtimestamp(now, timezone.utc)
    window = align_window(when, conf, schedule)
    if window is None or not window["opens"] <= when < window["closes"]:
        return no("outside the minutes before a session morning's start")
    if mine.get("day") == window["day"]:
        return no(f"the morning of {window['day']} was handled already")
    if resting:
        return no("the stack rests: the morning start sets the size")

    def held(why: str) -> dict:
        if not dry_run and mine.get("held") != f"{window['day']} {why}":   # one row per new reason, not one a minute
            mine["held"] = f"{window['day']} {why}"
            log_row(state_dir, {"at": when.isoformat(), "event": VM_ALIGN_EVENT, "result": "held", "by": "watchdog",
                                "session": window["day"], "reason": why[:400]})
        return no(why)
    if busy:
        return held(busy)
    have = have_fn()
    if have is None:
        return held("Docker does not report the VM size")
    if size_matches(have, sizes["session"]):
        if not dry_run:
            mine["day"] = window["day"]
        return no("the VM is at the session size")
    reason = (f"the VM is {_size_text(*have)} and the stack is up before the morning of {window['day']}: stopping it, "
              "setting the session size and starting it again (scripts\\mm.ps1 vm-align)")
    if dry_run:
        return {"action": "align", "reason": reason}
    mine["day"] = window["day"]
    mine.pop("held", None)
    start = dict(new_state.get("start") or state.get("start") or {})
    if start.get("day") != window["day"]:
        start = {"day": window["day"], "attempts": []}
    start["attempts"] = [float(t) for t in start.get("attempts") or []] + [now]
    start.pop("up_logged", None)
    new_state["start"] = start
    log_row(state_dir, {"at": when.isoformat(), "event": VM_ALIGN_EVENT, "result": "launched", "by": "watchdog",
                        "session": window["day"], "reason": reason})
    launch(ALIGN_ARGV)
    return {"action": "align", "reason": reason, "result": "vm-align launched"}


def vm_advice(now: datetime, conf: dict, schedule, state_dir: Path = STATE_DIR) -> str:
    """What was tried and who acts next when the VM is not at the size of the part of the day, in plain words for
    System > Health and the session incident: the newest attempt (a vm_size or vm_align row), then what follows by
    itself and what the owner may run, and when. Inside the session window there is never a step for the owner."""
    rows = [r for r in (last_vm_row(state_dir), last_row(state_dir, VM_ALIGN_EVENT)) if r]
    last = max(rows, key=lambda r: _parse_at(r.get("at")) or datetime.min.replace(tzinfo=timezone.utc), default=None)
    at = _parse_at((last or {}).get("at"))
    tried = (f"Last attempt {at.astimezone(POLICY.session_module().IST):%d %b %H:%M} IST ({last.get('by')}): "
             f"{last.get('result')}, {last.get('reason')}. " if last and at else "No switch was tried yet. ")
    window = align_window(now, conf, schedule)
    morning = (f"on the morning of {window['day']} the watchdog stops the stack at {_clock(window['opens'])} IST, sets "
               "the session size and starts it again by itself (not while a deploy, a rebuild, a job or a test run is "
               f"going; by hand between {_clock(window['by_hand'])} and {_clock(window['closes'])} IST: "
               "scripts\\mm.ps1 vm-align)" if window else "no session morning is ahead")
    if vm_part(now, conf, schedule)["freeze"]:
        return (f"{tried}Nothing restarts in the session: the stack runs as it is today and there is no step for the "
                f"owner. Tonight's rest sets the night size; {morning}.")
    return (f"{tried}The night rest sets the night size; {morning}. With the stack at rest, by hand: "
            "scripts\\mm.ps1 vm-size.")


def last_vm_rows(state_dir: Path, n: int = 2) -> list[dict]:
    """The newest ``n`` vm_size rows of the rest log, newest first."""
    try:
        lines = (state_dir / REST_LOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict] = []
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("event") == VM_SIZE_EVENT:
            out.append(row)
            if len(out) == n:
                break
    return out


def last_vm_row(state_dir: Path) -> dict | None:
    rows = last_vm_rows(state_dir, 1)
    return rows[0] if rows else None


def last_row(state_dir: Path, event: str) -> dict | None:
    """The newest rest-log row of ``event``."""
    try:
        lines = (state_dir / REST_LOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("event") == event:
            return row
    return None


def _blockers(row: dict | None) -> str:
    """The container names a refused row was blocked by ('' when it was refused for another reason)."""
    found = re.search(r"container\(s\) still run \(([^)]*)\)", str((row or {}).get("reason") or ""))
    return found.group(1) if row and row.get("result") == "refused" and found else ""


def vm_size_step(state: dict, new_state: dict, conf: dict, now: float, *, schedule, have_fn, state_dir: Path = STATE_DIR,
                 dry_run: bool, env=None) -> dict:
    """The watchdog's part (every run): it never switches anything (the morning start and the night rest do). Incidents:
    one per vm_size row that FAILED (a refusal is a plain row, never an incident), and one per session day when, inside
    the session window, the VM is not at the session size (the morning switch was refused or failed). ``have_fn`` () ->
    (MB, CPUs) or None, asked only inside the window, at most every VM_CHECK_EVERY_S."""
    mine = dict(state.get("vm_size") or {})
    new_state["vm_size"] = mine
    note: dict = {"action": "none", "incidents": []}
    last = last_vm_row(state_dir)
    if last and last.get("result") == "failed" and last.get("at") != mine.get("alerted_at"):
        if not dry_run:
            mine["alerted_at"] = last.get("at")
        note["incidents"].append({"service": "wsl-vm-size", "action": "report",
                                  "reason": f"WSL size switch to the {last.get('part')} size failed: {last.get('reason')}"})
    # review N2: the same running containers blocked two switch moments in a row: one plain alert naming them
    pair = last_vm_rows(state_dir, 2)
    blocked = _blockers(pair[0]) if len(pair) == 2 else ""
    if blocked and _blockers(pair[1]) == blocked and pair[0].get("at") != mine.get("blocked_alerted_at"):
        if not dry_run:
            mine["blocked_alerted_at"] = pair[0].get("at")
        note["incidents"].append({"service": "wsl-vm-size", "action": "report",
                                  "reason": f"The WSL size was not switched at the last two moments ({pair[1].get('at')}, "
                                            f"{pair[0].get('at')}) because these containers kept running: {blocked}. Stop "
                                            "them (or let the night rest stop the stack) so the size can switch."})
    sizes = vm_sizes(conf)
    if not vm_switch_on(env) or sizes is None:
        return {**note, "reason": "not switched on this machine (MM_WSL_VM_SWITCH=1) or deploy/ops.conf has no sizes"}
    part = vm_part(datetime.fromtimestamp(now, timezone.utc), conf, schedule)
    if not part["freeze"]:
        return {**note, "reason": "outside the session window: the morning start and the night rest set the size"}
    if mine.get("wrong_day") == part["day"]:
        return {**note, "reason": f"the wrong session size of {part['day']} was reported already"}
    if now - float(mine.get("checked_at") or 0) < VM_CHECK_EVERY_S:
        return {**note, "reason": "the VM size was checked less than 30 min ago"}
    have = have_fn()
    if not dry_run:
        mine["checked_at"] = now
    want = sizes["session"]
    if have is None or size_matches(have, want):
        return {**note, "reason": "the VM is at the session size" if have else "Docker does not report the VM size"}
    if not dry_run:
        mine["wrong_day"] = part["day"]
    # 19 Nov 2026: what was tried, who acts next and when (the old line named neither on a morning without a start)
    advice = vm_advice(datetime.fromtimestamp(now, timezone.utc), conf, schedule, state_dir)
    note["incidents"].append({"service": "wsl-vm-size", "action": "report",
                              "reason": f"The WSL VM is {_size_text(*have)} in the session of {part['day']}; the session "
                                        f"size is {_size_text(want['memory_mb'], want['cpus'])}. {advice}"})
    return {**note, "reason": "the VM is not at the session size"}


def further_account_lines(host) -> list[str]:
    """T-3313 (owner 12 Nov 2026): one line per further Kite account (kite_limits.yaml accounts; tracking its trades
    only). Its login is a check, never a blocker: the stack, market data and the collector run on the primary account.
    One account registered (or the list unreadable): no line."""
    code, body = host.http(KITE_ACCOUNTS_URL, 10)
    rows = [r for r in (body or {}).get("accounts") or [] if isinstance(r, dict) and not r.get("primary")] \
        if code == 200 and isinstance(body, dict) else []
    return [f"Kite {r.get('label') or r.get('account')}: logged in (its trades and positions are tracked)"
            if r.get("connected") else
            f"Kite {r.get('label') or r.get('account')}: NOT logged in yet (a check, not a blocker): log it in on "
            f"{KITE_LOGIN_PAGE} to track its trades; nothing else waits for it" for r in rows]


def do_start(host, *, state_dir: Path = STATE_DIR, wait_login: bool = True, login_wait_minutes: float = 180,
             healthy_wait_minutes: float = 15, facts_wait_minutes: float = 10, session: str | None = None,
             poll_seconds: float = 15, smoke_dir: Path = SMOKE_DIR, desktop_app=docker_desktop_app,
             engine_wait_minutes: float = ENGINE_WAIT_MINUTES, vm_align: bool = True,
             conf: dict | None = None, schedule=POLICY.READ, wslconfig: Path | None = None, mutex=None,
             vm_for: str | None = None, vm_by: str = "mm start") -> int:
    """The morning: everything up, ready, then the Kite login (the owner's only step) and what follows it.
    T-3804: before anything starts, the WSL VM is brought to the size of the part of the day (``do_vm_size``; on a
    trading morning the session size, only with the stack at rest, never inside or close to the session window); a
    failed or refused switch is said and logged and the start goes on with the size the VM has. ``vm_for`` /
    ``vm_by``: ``do_align``'s start shortly before a session morning asks for the session size under its own name."""
    host = _LoggedHost(host, state_dir / START_LOG)
    held = deploy_lock(smoke_dir)
    if held:   # T-2442: the deploy decides what runs; start again once it has finished
        host.say(f"a deploy is running ({held}): the start waits for it; run scripts\\mm.ps1 start again afterwards")
        return 3
    ok, line = ensure_engine(host, state_dir=state_dir, wait_minutes=engine_wait_minutes, poll_seconds=poll_seconds,
                             app=desktop_app)
    if not ok:
        host.say(f"stack start FAILED: {line}")
        return 1
    if vm_align:   # T-3804: while the stack still rests (resting marker on: the watchdog stays quiet), before it starts
        switch = do_vm_size(host, conf=conf, schedule=schedule, state_dir=state_dir, smoke_dir=smoke_dir,
                            wslconfig=wslconfig, by=vm_by, desktop_app=desktop_app, poll_seconds=poll_seconds,
                            quiet_unknown=True, mutex=mutex or mutex_busy, for_part=vm_for)
        # a failed switch may have left Docker stopped half way: the engine is asked (and started) again
        ok, line = (True, "") if switch != 1 else ensure_engine(host, state_dir=state_dir, wait_minutes=engine_wait_minutes, poll_seconds=poll_seconds,
                                 app=desktop_app)
        if not ok:
            host.say(f"stack start FAILED: {line}")
            return 1
    clear_marker(state_dir, RESTING_FILE)
    if session:   # the newest closed session: no automatic rest for its (catch-up) chain, the owner started the machine
        write_marker(state_dir, AWAKE_FILE, {"session": session, "since": host.now().isoformat(), "by": "mm start"})
    # T-2883: the local AI's outcome is always said and written to the rest log (5 Nov: nothing showed it was skipped)
    if not ai_always(state_dir.parent):
        ai_line = "local AI: this machine's ai-mode is on-demand, not started (scripts\\mm.ps1 ai on)"
    elif host.http(f"{OLLAMA_URL}/api/version", 5)[0] == 200:
        ai_line = "local AI (Ollama) already running"
    else:
        app = ollama_app()
        if app is None:   # 28 Oct: Ollama lives in D:\Programs\Ollama here; a missing AI never blocks the trading stack
            ai_line = "local AI (Ollama) not found: starting the stack without it (AI is optional)"
        else:
            ai_line = f"starting the local AI (Ollama): {app}"
            try:
                host.start(ollama_start_argv(app))
            except OSError as exc:
                ai_line = f"local AI (Ollama) did not start ({type(exc).__name__}): starting the stack without it"
    host.say(ai_line)
    log_row(state_dir, {"at": host.now().isoformat(), "event": "ai_start", "by": "mm start", "result": ai_line})
    # T-2442 (30 Oct: the morning start undid a web hotfix): what runs is the desired-stack record, per service, never
    # last-good.txt for every service (that is only the fallback while no record exists)
    good = last_good()
    recorded = desired_stack(smoke_dir)
    # T-2587: only the app services of services.json; a record written before a rename (decisions, server) still names
    # retired services, which are neither started nor shown
    desired = {s: h for s, h in desired_stack(smoke_dir, services=APP_SERVICES, fallback=good).items() if s in APP_SERVICES}
    # review 30 Oct (LOW a): settings_overview --expect-sha compares ideas' /version, so ideas' recorded commit
    sha = desired.get("ideas") or good
    if not sha:
        host.say("no desired-stack record and no last good release (local-data\\deploy-smoke): run a deploy first")
        return 2
    shown = (", ".join(f"{s} {h[:8]}" for s, h in sorted(desired.items())) if recorded
             else f"every service {sha[:8]} (last-good.txt)")
    host.say(f"starting the production stack from the desired-stack record: {shown} (no build)")
    code, out = host.run(START_DESIRED)
    if code != 0:
        host.say(f"stack start FAILED (Run-Docker exit {code}): {error_line(out)}")
        return 1
    for line in recreate_lines(out):   # T-3599: which containers the start recreated and why, kept in mm-start.log
        host.say(f"start-desired: {line}")
    # T-2123: the collector's own project, started from its existing image (-StartOnly: never a build, never a
    # recreate of a running collector, so allowed at any time); it joins the app network started just above
    feed_sha = feed_ref(smoke_dir) or sha   # T-2442: the collector's own record
    # 4 Nov 08:38 IST: `mm start` printed "collector start FAILED (Run-Docker exit 1)" while the collector ran healthy on
    # its recorded image (the morning start had started it at 08:00; feed-up refused in the change freeze because a
    # collector was running) and skipped every readiness step after it. A running collector is never started again.
    feed = collector_running(host, feed_sha)
    if feed["running"]:
        host.say(f"collector: {feed['line']}")
    else:
        host.say("starting the collector (its own project, existing image)")
        code, out = host.run(run_docker("feed-up", "-Ref", feed_sha, "-StartOnly"))
        if code != 0:
            again = collector_running(host, feed_sha)   # a start that raced the watchdog's own morning start
            if not again["running"]:
                host.say(f"collector start FAILED (Run-Docker exit {code}): {error_line(out)}")
                return 1
            host.say(f"collector: {again['line']} (Run-Docker exit {code} ignored: {error_line(out)})")
    deadline = host.now() + timedelta(minutes=healthy_wait_minutes)
    ok, missing = _healthy(host)
    while not ok and host.now() < deadline:
        host.sleep(poll_seconds)
        ok, missing = _healthy(host)
    if not ok:
        host.say(f"NOT HEALTHY after {healthy_wait_minutes:g} min: {', '.join(missing)} (scripts\\mm.ps1 smoke; docker logs)")
        return 1
    host.say("every service is healthy")
    python = console_python()
    c, out = host.run([python, str(ROOT / "scripts" / "settings_overview.py"), "--verify-live", "--expect-sha", sha],
                      timeout=300)
    host.say("policy check: " + ("POLICY OK" if c == 0 else "POLICY NOT VERIFIED (see below)"))
    if c != 0:
        for line in out.strip().splitlines()[-12:]:
            host.say(f"  {line}")
    c, out = host.run([python, str(ROOT / "scripts" / "go_no_go.py"), "--no-log"], timeout=300)
    host.say("morning readiness (before the Kite login, the Kite rows are expected to FAIL):")
    for line in out.strip().splitlines()[:40]:
        host.say(f"  {line}")
    host.say(f"NEXT: log in to Kite: {KITE_LOGIN_PAGE} (Zerodha Kite login). That is the only step; "
             "everything after it runs by itself.")
    if not wait_login:
        host.say("not waiting for the login (--no-wait): the jobs that need it run again on their own once you log in")
        return 0
    host.say(f"waiting for the Kite login (up to {login_wait_minutes:g} min)... jobs that need Kite wait for it too")
    deadline = host.now() + timedelta(minutes=login_wait_minutes)
    while True:
        code, health = host.http(f"{ORCH}/health", 10)
        if code == 200 and isinstance(health, dict) and health.get("zerodha") == "connected":
            break
        if host.now() >= deadline:
            host.say("no Kite login yet: log in, then run scripts\\mm.ps1 start again (or wait: the jobs run on the login)")
            return 1
        host.sleep(poll_seconds)
    host.say("Kite connected: waiting for the instrument list and warm-up (contract facts)")
    for line in further_account_lines(host):   # T-3313: each further account's own login line
        host.say(line)
    deadline = host.now() + timedelta(minutes=facts_wait_minutes)
    ms = POLICY.session_module()
    local = host.now().astimezone(ms.IST)
    ready = datetime.combine(local.date(), ms.INSTRUMENT_LIST_READY, ms.IST)   # T-1950: the day's Kite list exists
    if local < ready:
        host.say(f"the day's Kite instrument list exists from {ready:%H:%M} IST: the warm-up waits for it")
        deadline = ready + timedelta(minutes=facts_wait_minutes)
    while True:
        code, facts = host.http(f"{ORCH}/contract-facts", 10)
        state = (((facts or {}).get("symbols") or {}).get("NIFTY") or {}).get("state") if isinstance(facts, dict) else None
        if state == "FRESH" or host.now() >= deadline:
            host.say(f"contract facts: {state or 'not answering'}")
            break
        host.sleep(poll_seconds)
    c, out = host.run([python, str(ROOT / "scripts" / "go_no_go.py")], timeout=300)
    for line in out.strip().splitlines()[:40]:
        host.say(f"  {line}")
    code, bh = host.http(f"{ORCH}/batch-health", 20)
    if code == 200 and isinstance(bh, dict):
        results, version = bh.get("backtest_results") or {}, bh.get("backtest_version") or {}
        host.say(f"backtest results: {results.get('message') or results.get('state') or 'unknown'}")
        host.say(f"backtest version: {version.get('version_state') or 'unknown'}"
                 + (f" ({version.get('plain_reason')})" if version.get("plain_reason") else ""))
        chain = bh.get("chain") or {}
        if chain.get("line"):
            host.say(f"last chain: {chain['line']}")
        if chain.get("ready_line"):   # T-3203: what changed overnight and what waits for the owner's approval
            host.say(chain["ready_line"])
    host.say("GO" if c == 0 else "NO-GO: see the rows above (System > Health shows the same)")
    return 0 if c == 0 else 1


def main(argv: list[str] | None = None) -> int:   # pragma: no cover - CLI wiring
    ap = argparse.ArgumentParser(description="T-2063: night rest and morning start of the production stack")
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("rest")
    r.add_argument("session", nargs="?")
    rc = sub.add_parser("rest-collector")
    rc.add_argument("session", nargs="?")
    s = sub.add_parser("start")
    s.add_argument("--no-wait", action="store_true", help="do not wait for the Kite login")
    s.add_argument("--login-wait-minutes", type=float, default=180)
    up = sub.add_parser("ai-up", help="T-3495: start Ollama and the ai container (the watchdog, on use or for news)")
    up.add_argument("--by", choices=("use", "news"), default="use")
    sub.add_parser("engine", help="start Docker Desktop if its engine does not answer (Compact-Disks.ps1)")
    sub.add_parser("engine-restart", help="restart a frozen Docker engine, then start the stack (the watchdog)")
    sub.add_parser("ai-down", help="T-3495: stop the ai container after its idle spell (Ollama too while resting)")
    vs = sub.add_parser("vm-size", help="T-3804: bring the WSL VM to the size of the part of the day (deploy/ops.conf "
                                        "WSL_VM_*) with the stack at rest: restarts WSL and Docker, never inside the "
                                        "session window")
    vs.add_argument("--wake", action="store_true",
                    help="a deploy that starts the resting stack (it holds the deploy lock): the size the stack it "
                         "starts needs (the session size once the night's last rest time is over)")
    sub.add_parser("vm-align", help="T-3804: before a session morning, stop a stack that runs on another size, set the "
                                    "session size and start it again (the watchdog; by hand in the same minutes)")
    args = ap.parse_args(argv)
    if args.command == "engine-restart":
        return restart_engine(Host())
    if args.command == "engine":
        ok, line = ensure_engine(Host(), state_dir=STATE_DIR)
        print(line)
        return 0 if ok else 1
    if args.command == "ai-up":
        return do_ai_up(Host(), args.by)
    if args.command == "ai-down":
        return do_ai_down(Host())
    if args.command == "vm-size":
        return do_wake_size(Host()) if args.wake else do_vm_size(Host())
    if args.command == "vm-align":
        return do_align(Host())
    conf = POLICY.load_conf()
    now = datetime.now(timezone.utc)
    held = POLICY.freeze_at(now, conf)["held"]
    schedule = POLICY.session_reader(conf)
    newest = newest_closed_session(now, schedule)
    if args.command == "rest":
        session = args.session or (newest.isoformat() if newest else now.date().isoformat())
        return do_rest(Host(), session, freeze_held=held, conf=conf, schedule=schedule)
    if args.command == "rest-collector":
        session = args.session or (newest.isoformat() if newest else now.date().isoformat())
        return do_collector_rest(Host(), session, freeze_held=held, conf=conf, schedule=schedule)
    return do_start(Host(), wait_login=not args.no_wait, login_wait_minutes=args.login_wait_minutes,
                    session=newest.isoformat() if newest else None)


if __name__ == "__main__":   # pragma: no cover
    sys.exit(main())
