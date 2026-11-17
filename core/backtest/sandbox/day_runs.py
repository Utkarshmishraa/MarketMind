"""T-1392 (Test a day 7/8): the ONE Test-a-day runner, through a jobs spool, and the read side the TEST API serves.

    python -m backtest.sandbox.day_runs work      (the jobs loop starts it while a request waits; one run at a time)

Flow (each service writes only its own store, T-1640):

1. ``submit`` (decisions, POST /api/ideas/test-day/runs) writes one request file ``<requests>/<run_id>.json`` in
   the decisions-owned volume (MIA_TEST_DAY_REQUESTS_DIR). It refuses inside the change freeze
   (shared.session.change_freeze: deploy/ops.conf FREEZE_START / FREEZE_END on a trading day), a day without recorded
   data, and a second run while one waits or runs.
2. The jobs loop (jobs.loop) sees a waiting request (read-only mount of that volume) and starts ``work``,
   which runs the day in two child processes in the run folder ``<runs>/<run_id>`` of the jobs-owned volume
   (MIA_TEST_DAY_RUNS_DIR): ``backtest.sandbox.run_day`` (the live idea lanes on a simulated clock, fenced by the
   sandbox guard, address space capped) then ``backtest.sandbox.report`` (REPORT.md + report.json). ``status.json``
   in the run folder says QUEUED -> RUNNING -> DONE / FAILED / REFUSED.
3. The read side (decisions, read-only mount of the jobs volume): ``runs``, ``report`` and ``desk_at`` (the queue the
   Desk would have shown at a simulated instant, from the run's sandbox store, for the Desk TEST time slider).

T-3101 (owner 6 Nov 2026, "why it shows nothing are you not running it daily?": it never was, a run started only when
someone pressed the button): the after-close chain's job ``test_day_run`` (config/batches.yaml) runs the session itself
(``daily``), plus at most one recent recorded day that has no run yet. Jobs cannot write the decisions-owned spool, so
such a run's request lives in its own run folder (``request.json``); ``all_runs`` reads both. A failed or refused day
exits non-zero: the chain summary and the page both say so. ``days_view`` is the page's one row per recorded day,
including why a day has no run. Each finished run keeps its report and its sandbox database until the chain's
``run_retention`` job (backtest.sandbox.run_retention, T-3112) shrinks the older ones, only behind a verified copy on E:
(owner 6 Nov: data on D: is deleted only then).

Every answer is labelled SIMULATED / TEST. Sandbox only: temporary stores in the run folder, never the live store
(opened read-only to be copied), never Kite. Nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import socket
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

LABEL = "TEST / HISTORICAL REPLAY (SIMULATED)"
REQUESTS_ENV, RUNS_ENV = "MIA_TEST_DAY_REQUESTS_DIR", "MIA_TEST_DAY_RUNS_DIR"
STATUS_FILE = "status.json"
REQUEST_FILE = "request.json"   # T-3101: the chain's own runs (jobs cannot write the decisions-owned spool)
SANDBOX_DB = "sandbox/orchestrator.sqlite3"   # backtest.sandbox.run_day SANDBOX_DB
QUEUED, RUNNING, DONE, FAILED, REFUSED = "QUEUED", "RUNNING", "DONE", "FAILED", "REFUSED"
OPEN_STATES = (QUEUED, RUNNING)
CORE = Path(__file__).resolve().parents[2]
# T-2080 (26 Oct runs FAILED MemoryError at 988 MB resident: the 2 GB RLIMIT_AS cap counted virtual address space, which
# pyarrow / thread arenas reserve far beyond what is used): the guard is the run's resident-memory budget (run_day
# --memory-budget-mb, a clean ABORTED stop after the pass that passes it), inside the jobs container's 6 GB.
MEMORY_BUDGET_MB = 2048
TIMEOUT_S = 3600       # one step (run or report) stops after this; a full day measured 24 min on 24 Oct (T-1595)
ABANDONED_AFTER_S = 2 * TIMEOUT_S + 600   # T-3101: RUNNING longer than both steps' limits: its worker is gone
BACKFILL_DAYS = 10     # T-3101: how far back the chain fills a recorded day with no run, one day per night
DAYS_SHOWN = 30
CONFIG_ERROR = 2       # batches.yaml config_error_exit_codes: no runs folder configured
ABANDONED = "stopped without finishing (the jobs container restarted during the run)"


class TestDayError(Exception):
    """A refused request: ``status`` is the HTTP status the API answers with."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _dir(env: str) -> Path | None:
    value = os.getenv(env, "").strip()
    return Path(value) if value else None


def requests_dir() -> Path | None:
    return _dir(REQUESTS_ENV)


def runs_dir() -> Path | None:
    return _dir(RUNS_ENV)


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, body: dict) -> None:
    """Atomic: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True, default=str), encoding="utf-8")
    os.replace(tmp, path)


def recorded_days(data_dir: Path | None = None, limit: int = 30) -> list[str]:
    """The newest recorded sessions a run can use (the universe bars of the recorded data), newest first."""
    from backtest.alert_check import available_sessions, default_data_root
    root = data_dir or default_data_root()
    try:
        return sorted(available_sessions(root), reverse=True)[:limit]
    except (OSError, ValueError):
        return []


def freeze(now: datetime) -> dict:
    import shared.session
    f = shared.session.change_freeze(now)
    return {"held": f["held"], "start": f["start"], "end": f["end"], "day_state": f["state"], "note": f["note"]}


def run_id_for(day: str, now: datetime) -> str:
    return f"{day}_{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"


def _valid_run_id(run_id: str) -> str:
    day, _, stamp = str(run_id).partition("_")
    try:
        date.fromisoformat(day)
        datetime.strptime(stamp, "%Y%m%dT%H%M%SZ")
    except ValueError:
        raise TestDayError(404, f"no Test-a-day run {run_id!r}") from None
    return run_id


def _abandoned(status: dict | None, now: datetime) -> bool:
    """T-3101: a RUNNING status older than both steps' limits: nothing can still be running it, and left as it was it
    would refuse every later run ("one run at a time"), the daily one included."""
    if not status or status.get("state") != RUNNING:
        return False
    started = _epoch(status.get("started_at"))
    return started is not None and now.timestamp() - started > ABANDONED_AFTER_S


# T-3784 (16 Nov 2026: an evening deploy restarted the jobs container mid-run; its RUNNING mark then refused the night's
# run "one run at a time", the chain retried it and the night rest waited): a RUNNING mark names the process that owns
# it (container host name, kernel boot, pid and that pid's start time). Something that changes on every restart proves
# the owner gone, never the mark's age: the jobs worker clears such a mark (clear_stale) before it starts anything.
OWNER_GONE = "stopped without finishing: the process running it is gone (the jobs container restarted during the run)"


def _boot_id() -> str | None:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip() or None
    except OSError:
        return None


def _pid_start(pid: int) -> str | None:
    """The pid's start time in clock ticks since boot (/proc/<pid>/stat field 22): a reused pid has another one."""
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text(encoding="ascii", errors="replace")
    except (OSError, ValueError):
        return None
    fields = stat.rpartition(")")[2].split()   # the command name may hold spaces; the fields after it start at 3
    return fields[19] if len(fields) > 19 else None


def run_owner(pid: int | None = None) -> dict:
    """This process as the owner of a RUNNING mark."""
    pid = os.getpid() if pid is None else pid
    return {"host": socket.gethostname(), "boot_id": _boot_id(), "pid": pid, "pid_start": _pid_start(pid)}


def owner_gone(status: dict | None, here: dict | None = None, alive=None) -> str | None:
    """Why a RUNNING mark's owner is provably gone, else None. Only the jobs container (the one writer of the runs
    volume) may ask: any other container has another host name. ``here``: this process's run_owner(); ``alive(pid)``:
    the pid's current start time or None (tests). A mark without an owner was written by the code before T-3784,
    which cannot still be running after the deploy that brought this code (that deploy restarted the container)."""
    if not status or status.get("state") != RUNNING:
        return None
    owner = status.get("owner")
    if not isinstance(owner, dict) or not owner.get("pid"):
        return "its mark names no owner (written by the version before this one; the container restarted since)"
    here = here or run_owner()
    if owner.get("host") != here.get("host"):
        return f"it was started in container {owner.get('host')}, which has been replaced (now {here.get('host')})"
    if owner.get("boot_id") and here.get("boot_id") and owner["boot_id"] != here["boot_id"]:
        return "the machine restarted after it started"
    started = (alive or _pid_start)(owner["pid"])
    if started is None:
        return f"its process {owner['pid']} no longer exists"
    if owner.get("pid_start") and str(started) != str(owner["pid_start"]):
        return f"its process {owner['pid']} is gone (that number now belongs to a newer process)"
    return None


def clear_stale(runs: Path | None = None, now: datetime | None = None, here: dict | None = None,
                alive=None, label: str = "Test a day") -> list[dict]:
    """The jobs worker's first step: every RUNNING mark whose owner is gone becomes FAILED with the reason, so it
    never refuses a later run. Returns the statuses it changed (jobs container only: see owner_gone). The one rule of
    every jobs spool with RUNNING marks: Test a day and Test a setup (backtest.setup_runs, ``label`` names it)."""
    runs = runs or runs_dir()
    if runs is None or not runs.is_dir():
        return []
    now = now or datetime.now(timezone.utc)
    cleared = []
    for path in sorted(runs.glob(f"*/{STATUS_FILE}")):
        status = _read_json(path)
        why = owner_gone(status, here, alive)
        if why is None:
            continue
        body = {**status, "state": FAILED, "finished_at": now.isoformat(), "error": f"{OWNER_GONE}: {why}"}
        _write_json(path, body)
        cleared.append(body)
    if cleared:
        print(f"{label}: cleared a stale running mark: " + "; ".join(
            f"{c.get('session') or c.get('run_id')} ({c['error']})" for c in cleared), file=sys.stderr, flush=True)
    return cleared


def state_of(request: dict, runs: Path | None, now: datetime | None = None) -> dict:
    """A request with its run folder's status.json (QUEUED while the jobs worker has not started it)."""
    status = _read_json(runs / request["run_id"] / STATUS_FILE) if runs else None
    out = {**request, **(status or {"state": QUEUED})}
    if _abandoned(status, now or datetime.now(timezone.utc)):
        out.update(state=FAILED, error=ABANDONED)
    manifest = _read_json(runs / request["run_id"] / "manifest.json") if runs and status else None
    if manifest and isinstance(manifest.get("window"), dict):
        out["window"] = manifest["window"]   # the simulated span (the Desk TEST slider's range)
    # T-3101: an older finished run keeps its report but not its sandbox database: the Desk cannot open it
    out["desk_store"] = bool(runs and (runs / request["run_id"] / SANDBOX_DB).is_file())
    return out


def all_runs(requests: Path | None = None, runs: Path | None = None, now: datetime | None = None) -> list[dict]:
    """Every request (the button's spool and the chain's own run folders) with its state, newest first."""
    requests = requests or requests_dir()
    runs = runs or runs_dir()
    rows = {}
    if requests is not None and requests.is_dir():
        rows.update({r["run_id"]: r for p in requests.glob("*.json") if (r := _read_json(p)) and r.get("run_id")})
    if runs is not None and runs.is_dir():
        rows.update({r["run_id"]: r for p in runs.glob(f"*/{REQUEST_FILE}") if (r := _read_json(p)) and r.get("run_id")})
    return sorted((state_of(r, runs, now) for r in rows.values()), key=lambda r: r["run_id"], reverse=True)


def waiting(requests: Path | None = None, runs: Path | None = None) -> list[dict]:
    """Requests the worker has not started yet, oldest first (never a chain run: the chain starts its own at once)."""
    return sorted((r for r in all_runs(requests, runs) if r["state"] == QUEUED and not r.get("scheduled")),
                  key=lambda r: r["requested_at"])


def submit(day: str, now: datetime, *, requests: Path | None = None, runs: Path | None = None,
           days: list[str] | None = None) -> dict:
    requests = requests or requests_dir()
    if requests is None:
        raise TestDayError(503, f"Test a day is not set up on this machine ({REQUESTS_ENV} unset)")
    try:
        day = date.fromisoformat(str(day)).isoformat()
    except ValueError:
        raise TestDayError(400, "session must be a date like 2026-10-22") from None
    f = freeze(now)
    if f["held"]:
        raise TestDayError(423, f"Test a day runs outside {f['start']}-{f['end']} IST on trading days (the change "
                                "freeze): a run is heavy and shares the machine with the live system.")
    if day not in (days if days is not None else recorded_days()):
        raise TestDayError(400, f"{day} is not a recorded day a run can use.")
    busy = [r for r in all_runs(requests, runs) if r["state"] in OPEN_STATES]
    if busy:
        raise TestDayError(409, f"A run of {busy[0]['session']} is {busy[0]['state'].lower()}; one run at a time.")
    request = {"run_id": run_id_for(day, now), "session": day, "requested_at": now.isoformat(), "label": LABEL}
    _write_json(requests / f"{request['run_id']}.json", request)
    return {**request, "state": QUEUED}


def summary(run_id: str, runs: Path | None = None) -> dict | None:
    """The short answer of a finished run (from its report.json): alerts, trades, diff counts, data gaps."""
    runs = runs or runs_dir()
    rep = _read_json(runs / run_id / "report.json") if runs else None
    if rep is None:
        return None
    sim = rep.get("sim") or {}
    return {"label": rep.get("label"), "status": (rep.get("run") or {}).get("status"),
            "alerts": len(sim.get("alerts") or []), "watch_only": len(sim.get("watch_only") or []),
            "diff": (rep.get("diff") or {}).get("counts"), "data_gaps": rep.get("data_gaps"),
            "live_unavailable": rep.get("live_unavailable"), "warnings": (rep.get("run") or {}).get("warnings") or []}


def days_view(days: list[str], runs_list: list[dict], limit: int = DAYS_SHOWN) -> list[dict]:
    """T-3101: one row per recorded day, newest first: its newest run (``all_runs`` order), or why it has none. Pure."""
    newest: dict[str, dict] = {}
    for run in runs_list:
        newest.setdefault(run.get("session"), run)
    daily_days = [r["session"] for r in runs_list if r.get("scheduled")]
    since = min(daily_days) if daily_days else None
    rows = []
    for day in days[:limit]:
        run = newest.get(day)
        if run is not None:
            rows.append({"session": day, "state": run["state"], "run_id": run["run_id"], "error": run.get("error"),
                         "scheduled": bool(run.get("scheduled")), "desk_store": run.get("desk_store"),
                         "window": run.get("window"), "summary": run.get("summary")})
        elif since is None or day < since:
            rows.append({"session": day, "state": "NOT_RUN", "reason": "before the daily test started: the last "
                         f"{BACKFILL_DAYS} days fill in one per night, or press Run this day"})
        else:
            rows.append({"session": day, "state": "NOT_RUN", "reason": "the after-close chain did not run it (see "
                         "System > Jobs for that night); it fills in on a later night, or press Run this day"})
    return rows


def report(run_id: str, runs: Path | None = None) -> dict:
    runs = runs or runs_dir()
    _valid_run_id(run_id)
    rep = _read_json(runs / run_id / "report.json") if runs else None
    if rep is None:
        raise TestDayError(404, f"run {run_id} has no report yet")
    return {**rep, "test": True, "label": rep.get("label") or LABEL}


def _ro(path: Path) -> sqlite3.Connection:
    """A FINISHED run's sandbox store (desk_at opens it only once status.json says DONE, written after both child
    processes exited, so nothing writes it again). Runtime review 4 Nov item 7 (40 HTTP 500 in 5 ms on 3 Nov 01:29
    IST): the sandbox is a WAL database (IdeaStore.connect) and ideas mounts jobs-state read-only; once it is closed it
    has no -wal / -shm, and a ``mode=ro`` open must then create the -shm ("unable to open database file",
    https://www.sqlite.org/wal.html#readonly, read 4 Nov 2026). ``immutable=1`` never touches -wal / -shm and is safe
    only because the run is final; a live store is never opened this way."""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)   # never a write to a run
    conn.row_factory = sqlite3.Row
    return conn


def _epoch(text) -> float | None:
    try:
        at = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def status_at(row: dict, at: float) -> str:
    """An inbox row's status at the instant ``at``: the last status transition (history) at or before it."""
    status = "PENDING"
    for step in row.get("history") or []:
        when = _epoch(step.get("at"))
        if when is not None and when <= at and step.get("to"):
            status = step["to"]
    return status


def _inbox_rows(db: Path) -> list[dict]:
    """Every inbox row of a FINISHED run's sandbox store, parsed once per file state (config_cache.memo_by_stat: the
    run never changes, so a slider move no longer re-reads and re-parses the whole store). Shared: never mutated."""
    from config_cache import memo_by_stat
    from ideas.inbox import Inbox

    def read() -> list[dict]:
        conn = _ro(db)
        try:
            return [Inbox._row(r) for r in conn.execute("SELECT * FROM notification_inbox ORDER BY received_at, event_id")]
        finally:
            conn.close()
    return memo_by_stat(("t2819_desk_rows", str(db)), [db], read)


def desk_item(row: dict, shown: str, when: float) -> dict:
    """T-2819: one queue row in the shape the live Desk list gets (``read_views.list_row``: the backtest summary and
    the compact backtest-gate record, PASS checks without reason text; ``desk_trim``: the fields no Desk reader uses),
    as it stood at ``when``: its status then, only the status changes up to then, and no decision taken later
    (``decided_at`` / ``decision_snapshot``). The case-file keys the Desk reads from the row itself stay (a TEST row
    has no GET /inbox/{event_id} to read them from). A copy; ``row`` is not changed."""
    from ideas.ideas.read_views import desk_trim, list_row
    item = list_row({**row}, actionable=True)
    item = desk_trim(item)
    item["history"] = [h for h in row.get("history") or [] if (_epoch(h.get("at")) or math.inf) <= when]
    item.update(status=shown, test=True, decided_at=None, decision_snapshot=None)
    return item


def desk_at(run_id: str, at: datetime, runs: Path | None = None) -> dict:
    """The run's approval queue as the Desk would have shown it at the simulated instant ``at``: every inbox row
    received by then, with its status at that instant (a row decided, lapsed or ended later is still PENDING then).
    The same item shape as GET /inbox?mode=replay&view=queue, so the Desk's TEST rows read it unchanged.

    T-2819 (live check 5 Nov: one slider minute answered 14.3 MB in 1.06 s): every move re-read the whole store and sent
    each pending row in full (the level inputs and evidence copies, the full backtest records, every later status
    change and the later decision). The rows are now parsed once per run and each is sent in the live Desk list's shape
    as it stood at that minute (``desk_item``)."""
    runs = runs or runs_dir()
    _valid_run_id(run_id)
    db = runs / run_id / SANDBOX_DB if runs else None
    status = _read_json(runs / run_id / STATUS_FILE) if runs else None
    if db is None or not db.is_file() or (status or {}).get("state") != DONE:
        raise TestDayError(404, f"run {run_id} has no finished sandbox store")
    when = at.timestamp()
    rows = _inbox_rows(db)
    items = []
    times = []
    for row in rows:
        received = _epoch(row.get("received_at"))
        if received is not None:
            times.append(received)
        if received is None or received > when:
            continue
        shown = status_at(row, when)
        if shown != "PENDING":
            continue
        items.append(desk_item(row, shown, when))
    # Part 9 (owner 4 Nov 2026, "Test Data shows nothing"): the slider opened at the window's start, before the run's first
    # row, so the Desk drew an empty TEST queue with no reason. The answer now says how many rows the run recorded and when
    # its first one came, so the Desk opens there and an empty instant says why.
    first = datetime.fromtimestamp(min(times), timezone.utc).isoformat() if times else None
    return {"mode": "REPLAY", "test": True, "label": LABEL, "run_id": run_id, "session": status.get("session"),
            "at": at.isoformat(), "items": items, "rows_total": len(rows), "first_at": first}


# ----------------------------------------------------------------------------- the jobs worker

def _child(cmd: list[str], timeout_s: int) -> str | None:
    """Run one step as a low-priority child process; None when it finished, else the reason it did not."""
    nice = (lambda: os.nice(10)) if hasattr(os, "nice") else None
    try:
        proc = subprocess.run(cmd, cwd=str(CORE), capture_output=True, text=True, timeout=timeout_s, preexec_fn=nice)
    except subprocess.TimeoutExpired:
        return f"stopped after {timeout_s // 60} minutes"
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:] or [f"exit {proc.returncode}"]
        return tail[0][:300]
    return None


def work(now: datetime | None = None, *, requests: Path | None = None, runs: Path | None = None,
         runner=None) -> dict | None:
    """Run the oldest waiting request (one per call). ``runner(cmd, timeout_s)`` -> None | reason (tests)."""
    now = now or datetime.now(timezone.utc)
    runs = runs or runs_dir()
    clear_stale(runs, now)
    pending = waiting(requests, runs)
    if not pending or runs is None:
        return None
    return _execute(pending[0], now, runs, runner)


def _execute(req: dict, now: datetime, runs: Path, runner=None) -> dict | None:
    """One day through its two steps in the run folder; the final status.json is the answer."""
    out = runs / req["run_id"]
    base = {"run_id": req["run_id"], "session": req["session"], "label": LABEL}
    f = freeze(now)
    if f["held"]:
        _write_json(out / STATUS_FILE, {**base, "state": REFUSED, "finished_at": now.isoformat(),
                                        "error": f"refused inside the change freeze {f['start']}-{f['end']} IST"})
        return _read_json(out / STATUS_FILE)
    _write_json(out / STATUS_FILE, {**base, "state": RUNNING, "started_at": now.isoformat(),
                                    "owner": run_owner()})
    runner = runner or _child
    py = sys.executable
    source = os.getenv("ORCHESTRATOR_DB_PATH", "").strip()
    data = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
    run_cmd = [py, "-m", "backtest.sandbox.run_day", "--date", req["session"], "--out", str(out),
               "--memory-budget-mb", str(MEMORY_BUDGET_MB)]
    if source:
        run_cmd += ["--orchestrator-db", source]
    if data:
        run_cmd += ["--data-dir", data]
    error = runner(run_cmd, TIMEOUT_S)
    if error is None:
        error = runner([py, "-m", "backtest.sandbox.report", "--run", str(out)], TIMEOUT_S)
    finished = datetime.now(timezone.utc).isoformat()
    _write_json(out / STATUS_FILE, {**base, "state": FAILED if error else DONE, "started_at": now.isoformat(),
                                    "finished_at": finished, "error": error})
    return _read_json(out / STATUS_FILE)


def _start_scheduled(day: str, now: datetime, runs: Path, runner=None, refused: str | None = None) -> dict | None:
    """A chain run: its request in its own run folder (shown like any run), refused with the reason or executed."""
    req = {"run_id": run_id_for(day, now), "session": day, "requested_at": now.isoformat(), "label": LABEL,
           "scheduled": True}
    _write_json(runs / req["run_id"] / REQUEST_FILE, req)
    if refused:
        _write_json(runs / req["run_id"] / STATUS_FILE, {"run_id": req["run_id"], "session": day, "label": LABEL,
                                                         "state": REFUSED, "finished_at": now.isoformat(), "error": refused})
        return _read_json(runs / req["run_id"] / STATUS_FILE)
    from shared.observability.progress import Progress
    progress = Progress("test a day")
    progress.start(f"session {day} (recorded data, SIMULATED)")
    out = _execute(req, now, runs, runner)
    progress.finish(f"session {day} {(out or {}).get('state') or 'no status'}")
    return out


def daily(session: str, now: datetime | None = None, *, requests: Path | None = None, runs: Path | None = None,
          runner=None, days: list[str] | None = None, backfill_days: int = BACKFILL_DAYS) -> list[dict]:
    """T-3101: the chain's run: ``session`` unless it already has a finished run, then at most one recent recorded day
    with no run at all (a day that failed keeps its failure; the button re-runs it). Recorded data only. Returns the
    final status of each run started; a session with no recorded data or a run in the way is REFUSED with the reason,
    so the failure shows on the page and in the chain summary."""
    clock = (lambda: now) if now is not None else (lambda: datetime.now(timezone.utc))
    requests, runs = requests or requests_dir(), runs or runs_dir()
    if runs is None:
        raise TestDayError(503, f"Test a day is not set up on this machine ({RUNS_ENV} unset)")
    recorded = days if days is not None else recorded_days()
    clear_stale(runs, clock())
    known = all_runs(requests, runs, clock())
    busy = next((r for r in known if r["state"] in OPEN_STATES), None)
    ran: list[dict] = []
    if not any(r.get("session") == session and r["state"] == DONE for r in known):
        why = (f"a run of {busy['session']} was still {busy['state'].lower()}; one run at a time" if busy
               else None if session in recorded else f"no recorded data for {session}")
        ran.append(_start_scheduled(session, clock(), runs, runner, refused=why))
    if not busy and backfill_days:
        have = {r.get("session") for r in known} | {session}
        missing = [d for d in recorded[:backfill_days] if d not in have]
        if missing:   # the newest missing day; the next night takes the next one
            ran.append(_start_scheduled(missing[0], clock(), runs, runner))
    return ran


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Test a day: the jobs-spool worker (SIMULATED; no Kite, no orders).")
    parser.add_argument("command", choices=("work", "daily"))
    parser.add_argument("--session", help="daily: the session to test, YYYY-MM-DD")
    parser.add_argument("--backfill-days", type=int, default=BACKFILL_DAYS)
    args = parser.parse_args(argv)
    if args.command == "daily":
        return _daily_main(args)
    result = work()
    print(json.dumps(result or {"state": "NOTHING_WAITING"}), flush=True)
    return 0 if not result or result.get("state") != FAILED else 1


def _daily_main(args) -> int:
    """The chain job: exit 0 when every started run finished, 1 with the reason on stderr (the chain records it)."""
    if not args.session:
        print("daily needs --session", file=sys.stderr)
        return CONFIG_ERROR
    try:
        ran = daily(args.session, backfill_days=args.backfill_days)
    except TestDayError as exc:
        print(str(exc), file=sys.stderr)
        return CONFIG_ERROR
    print(json.dumps(ran or [{"state": "ALREADY_DONE", "session": args.session}]), flush=True)
    bad = [r for r in ran if not r or r.get("state") != DONE]
    for r in bad:
        print(f"Test a day {(r or {}).get('session')}: {(r or {}).get('state')} {(r or {}).get('error') or ''}".strip(),
              file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
