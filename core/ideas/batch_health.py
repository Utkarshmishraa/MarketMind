"""After-close batch health for the Batch page and the Operations tab (T-216).

Read-only view joined from three places that already exist:
- the batch scheduler's per-job, per-session state and the scheduler view the jobs container writes beside it
  (shared.contracts.scheduler_view, T-3004: this service never imports the jobs package),
- the market-event source files (`market_events`, config/market_events.yaml): OK / UNAVAILABLE per source,
- the F&O ban-list store (`ideas/ban_list.py`): was a list loaded for today's session?

Alerts are computed from that state, so a failed run is visible even when its telemetry never reached the
collector; the collector's own batch incidents (`Operations.events`) are attached as history.
Opening this view never runs a job, downloads anything or calls a broker.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from fastapi import APIRouter

from ideas.clock import IST
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2519: the one list of the data folders
from ideas.http_perf import json_off_loop, off_loop_json
from shared.contracts import scheduler_view

INCIDENT, WARNING = "INCIDENT", "WARNING"
FAILED_STATES = ("FAILED", "TIMEOUT")
# the after-close chain's last job (jobs.chain SUMMARY_JOB): it writes the chain summary, so it is not counted as a chain job
CHAIN_SUMMARY_JOB = "chain_summary"
EVENTS_JOB = "market_events.cli"   # module of the job that downloads the event sources and the ban list


def minute_history_coverage(session: date, *, data_dir: Path | None = None) -> dict:
    """Verify the actual Windows-backed minute archive without decoding candle values.

    The batch scheduler's execution ledger is intentionally separate from stored data. Docker does not run the WSL
    scheduler, so a missing ledger entry must not imply that the archive is missing (or that a job succeeded).
    Each archive file has a top-level ``to`` field and ends with its final candle; read only those small regions.
    T-1686: the scan (head + tail of ~220 files on the Windows-backed volume, 189 ms cold in the decisions container)
    runs again only when a file was added, removed or changed size or mtime (config_cache.memo_by_stat); it used to run
    again after every 60 s, so each System open after a minute paid the cold scan.
    """
    from config_cache import memo_by_stat
    if data_dir is None:
        configured = os.getenv("MIA_MINUTE_HISTORY_DIR")
        if configured:
            data_dir = Path(configured)
        else:
            root = Path(os.getenv("MIA_BACKTEST_DATA_DIR") or BACKTEST_DATA_DIR)
            data_dir = root / "minute_history" / "minute"
    target, folder = session.isoformat(), Path(data_dir)
    try:
        files = sorted(folder.glob("*.json"))
    except OSError:
        files = []
    scan = _scan_minute_history_coverage
    current = _minute_history_universe()
    key = ("minute_history", scan, str(folder), target, tuple(sorted(current)) if current else None)
    return dict(memo_by_stat(key, files, lambda: scan(target, files, current)))


def _minute_history_universe() -> set[str] | None:
    """File stems of today's minute_history universe (the one list in shared.contracts.minute_universe, T-2262);
    None when the catalogue cannot be read, so the old count over every file applies rather than a silent pass
    (T-1960)."""
    from shared.contracts.minute_universe import minute_history_symbols
    try:
        return set(minute_history_symbols()) or None
    except (OSError, ValueError, KeyError, TypeError):   # no readable catalogue: all files, never an empty universe
        return None


def _scan_minute_history_coverage(target: str, files: list[Path], current: set[str] | None = None) -> dict:
    """``current``: file stems of the live universe. Files outside it (renamed or delisted symbols) are kept as
    history and listed in ``not_in_universe``; they never count toward, or against, readiness (T-1960)."""
    outside = sorted(p.stem for p in files if current is not None and p.stem not in current)
    if current is not None:
        files = [p for p in files if p.stem in current]
    if not files:
        return {"session": target, "state": "UNAVAILABLE", "files_with_session": 0, "files_total": 0,
                "source": "Windows-backed minute_history archive"}

    covered = 0
    latest = None
    missing: list[str] = []
    for path in files:
        try:
            with path.open("rb") as handle:
                head = handle.read(4096)
                handle.seek(max(0, path.stat().st_size - 4096))
                tail = handle.read(4096)
        except OSError:
            continue
        # ``to`` is written in the metadata header; the last candle timestamp is at EOF. Require both so a
        # requested range ending on the target day with an empty/partial file cannot count as synced.
        end = re.search(rb'"to"\s*:\s*"(\d{4}-\d{2}-\d{2})"', head)
        stamps = re.findall(rb'"(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}:\d{2}', tail)
        last_candle = stamps[-1].decode("ascii") if stamps else None
        if end and last_candle and end.group(1).decode("ascii") >= target and last_candle >= target:
            covered += 1
        else:
            missing.append(path.stem)
        if last_candle and (latest is None or last_candle > latest):
            latest = last_candle
    state = "SYNCED" if covered == len(files) else "PARTIAL" if covered else "NOT_SYNCED"
    result = {"session": target, "state": state, "files_with_session": covered, "files_total": len(files),
              "latest_candle_session": latest, "source": "Windows-backed minute_history archive"}
    if missing:
        result["missing_symbols"] = missing
    if outside:
        result["not_in_universe"] = outside
    return result


def _latest(sessions: dict) -> tuple[str | None, dict]:
    if not sessions:
        return None, {}
    key = max(sessions)
    return key, sessions[key] or {}


def _jobs(settings, state: dict) -> list[dict]:
    rows = []
    for job in settings.jobs:
        sessions = state.get("jobs", {}).get(job.name, {})
        session, record = _latest(sessions)
        ok = sorted(d for d, r in sessions.items() if (r or {}).get("status") == "SUCCESS")
        reason = record.get("reason")
        if record.get("retry_status") and record.get("status") in FAILED_STATES:
            # T-930: what the scheduler does next, in the text both the Batch page and the Operations strip show.
            reason = f"{reason or 'no reason recorded'}; {record['retry_status']}"
        rows.append({"job": job.name, "module": job.module, "session": session,
                     "status": record.get("status") or "NEVER_RUN", "attempts": record.get("attempts"),
                     "exit_code": record.get("exit_code"), "reason": reason,
                     "started_at": record.get("started_at"), "finished_at": record.get("finished_at"),
                     "last_success_session": ok[-1] if ok else None,
                     "max_retries": job.max_retries, "timeout_seconds": job.timeout_seconds,
                     # T-930: capped retry round (jobs.retry_policy)
                     "failure_class": record.get("failure_class"), "next_attempt_at": record.get("next_attempt_at"),
                     "retry_stopped": bool(record.get("stopped")), "retry_status": record.get("retry_status"),
                     "plain_reason": record.get("plain_reason"),   # T-1659: DEPENDENCY_DOWN in plain words
                     "retry_until": record.get("retry_until")})    # T-1746: LOGIN_NEEDED: run again until then
    return rows


# T-1659 (owner 24 Oct: Paper Replay "failed with exit code 2" because its pre-registration was not in that image): a
# job that stopped on a missing input file says which file, in plain words, and whether the running version has it.
_MISSING_FILE = re.compile(r"(?P<what>pre-registration )?(?P<path>[\w./-]+\.(?:md|ya?ml|json|csv|txt|sqlite3))"
                           r"\s+(?:not found|is missing|does not exist)", re.I)
_ROOTS = (Path(__file__).resolve().parents[1], Path(__file__).resolve().parents[2])   # the core/ folder, the repo


def missing_file_text(reason: str | None, roots: tuple[Path, ...] = _ROOTS, build: str | None = None) -> str | None:
    """'a study file it needs (<path>) was missing in that version; fixed since: the running version (build x) has
    it' for a failure on a missing input file, else None."""
    match = _MISSING_FILE.search(reason or "")
    if not match:
        return None
    path = match.group("path")
    kind = "a study file it needs" if match.group("what") else "a file it needs"
    text = f"{kind} ({path}) was missing in that version"
    present = any((root / path).is_file() for root in roots)
    build = (build if build is not None else os.getenv("MARKETMIND_BUILD_SHA", "")).strip()[:8]
    if present:
        return text + (f"; fixed since: the running version (build {build}) has it" if build
                       else "; fixed since: the running version has it")
    return text + "; still missing in the running version"


def login_waiting(row: dict, now: datetime) -> bool:
    """T-1751: a job stopped on a dead Kite login (LOGIN_NEEDED, T-1746) that later passes still run inside its window."""
    if row.get("failure_class") != "LOGIN_NEEDED" or row.get("retry_stopped") or not row.get("retry_until"):
        return False
    try:
        return now < datetime.fromisoformat(str(row["retry_until"]))
    except (TypeError, ValueError):
        return False   # an unreadable end: not waiting (the alert stays an INCIDENT)


def plain_failure(row: dict, now: datetime | None = None) -> str | None:
    """The plain-words cause of a failed job row, when one is known (System / Operations incident line)."""
    if row.get("failure_class") == "LOGIN_NEEDED":
        # T-1751: was the raw runner text ("Kite session expired ... exit 77") with no word on what happens next
        if now is not None and login_waiting(row, now):
            until = datetime.fromisoformat(str(row["retry_until"])).astimezone(IST)
            return (f"waiting for today's Kite login: it runs again by itself after you log in (until "
                    f"{until:%a %d %b %H:%M} IST)")
        return "it needed a Kite login that did not happen before its window ended; it runs again for the next session"
    if row.get("failure_class") == "DEPENDENCY_DOWN" and row.get("plain_reason"):
        if row.get("retry_stopped"):
            return f"{row['plain_reason']}, and it was still down when the job's window ended"
        return row["plain_reason"]
    return missing_file_text(row.get("reason"))


def _sources(events_config: dict, store_status: list[dict]) -> list[dict]:
    enabled = {name for name, cfg in (events_config.get("sources") or {}).items() if (cfg or {}).get("enabled")}
    return [row for row in store_status if row.get("source") in enabled]


def _ban_route(events_config: dict) -> str | None:
    push_url = ((events_config.get("sources") or {}).get("nse_fo_ban") or {}).get("push_url") or ""
    return urlparse(push_url).path or None


# T-1002: the supervisor's failure-streak events (shared/observability/supervisor.py), newest first from the collector.
WORKER_INCIDENT_EVENTS = ("worker_failing", "worker_recovered", "supervisor_started")


def _when(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


REDEPLOY_WAIT_HOURS = 24.0     # review S3: a fixed-and-waiting failure turns back into an incident after this
NIGHT_AFTER_SLOT_HOURS = 15.0  # the after-close chain runs from its first slot through the night (05:58 on 17 Nov)


def waiting_until(deployed: datetime, settings) -> datetime:
    """Review S3: until when a failure fixed by a deploy may wait: 24 h after the deploy, or the night after its next
    after-close slot (the first batch slot after the deploy, from the scheduler view), whichever comes first."""
    until = deployed + timedelta(hours=REDEPLOY_WAIT_HOURS)
    day = deployed.astimezone(IST).date()
    for i in range(4):
        hold = settings.hold(day + timedelta(days=i)) if hasattr(settings, "hold") else None
        if hold:
            slot = datetime.combine(day + timedelta(days=i), hold[1], IST)
            if slot > deployed:
                return min(until, slot + timedelta(hours=NIGHT_AFTER_SLOT_HOURS))
    return until


def jobs_deployed_at(state_dir: Path | None) -> datetime | None:
    """T-3809: when the jobs service was last deployed (a whole-app deploy, a rollback or its own), from the host
    watchdog's copy of the deploy record (deploys.json in the read-only watchdog folder); None when it is not there."""
    if state_dir is None:
        return None
    try:
        rows = json.loads((state_dir / "deploys.json").read_text(encoding="utf-8")).get("rows") or []
    except (OSError, ValueError, AttributeError):
        return None
    # review S3: a rollback (an older build) is never a fix, and only a deploy that rebuilt the jobs service counts
    times = [_when(r.get("at")) for r in rows if isinstance(r, dict) and r.get("reached") and not r.get("rollback")
             and r.get("target") in ("all", "jobs")]
    times = [t for t in times if t is not None]
    return max(times) if times else None


def worker_alerts(events: list[dict] | None) -> list[dict]:
    """One INCIDENT per supervised loop whose newest streak event is `worker_failing`. A later `worker_recovered`
    clears it; so does a later `supervisor_started` of the same service (that process restarted, so its streak
    state is gone; a loop that still fails raises a fresh incident after N passes). `events` are newest first."""
    restarted: set[str] = set()
    decided: set[tuple[str, str]] = set()
    alerts: list[dict] = []
    for event in events or []:
        service, name = str(event.get("service") or "?"), event.get("event")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if name == "supervisor_started":
            restarted.add(service)
            continue
        worker = str(data.get("worker") or "?")
        key = (service, worker)
        if service in restarted or key in decided:
            continue
        decided.add(key)
        if name != "worker_failing":
            continue
        count, since = data.get("consecutive_failures"), data.get("failing_since")
        error = data.get("error") or data.get("error_class") or "no error text"
        alerts.append({"severity": INCIDENT, "kind": "WORKER_FAILING", "job": f"{service.lower()} {worker}",
                       "service": service, "worker": worker, "at": event.get("timestamp"), "attempts": count,
                       "reason": data.get("error_class"), "failing_since": since,
                       "message": f"{worker} ({service}) has failed {count} passes in a row since "
                                  f"{since or 'an unknown time'}: {error}. It keeps retrying; this clears when a pass "
                                  f"succeeds."})
    return alerts


def build_snapshot(*, settings, state: dict, events_config: dict, source_status: list[dict],
                   ban_loaded: Callable[[date], bool], is_trading_day: Callable[[date], bool | None],
                   today: date, observed_at: datetime, incidents: list[dict] | None = None,
                   ban_fallback: Callable[[date], dict | None] | None = None,
                   backtest_results: dict | None = None, worker_events: list[dict] | None = None,
                   backtest_version: dict | None = None, jobs_deployed_at: datetime | None = None) -> dict:
    """``settings``: anything with ``jobs`` (name, module, max_retries, timeout_seconds) and ``advisory`` (the
    scheduler view, shared.contracts.scheduler_view.View)."""
    jobs = _jobs(settings, state)
    sources = _sources(events_config, source_status)
    unavailable = [s for s in sources if s.get("status") != "OK"]
    alerts: list[dict] = worker_alerts(worker_events)
    for row in jobs:
        if row["status"] not in FAILED_STATES:
            continue
        advisory = row["job"] in settings.advisory
        # T-1659: a service that was not running is a WARNING while the job can still run in its window (the scheduler
        # retries it); once the window is missed the round is stopped and it is an INCIDENT.
        waiting = (row["failure_class"] == "DEPENDENCY_DOWN" and not row["retry_stopped"]) or login_waiting(row, observed_at)
        # T-930: the runner's reason already says "stopped after N attempt(s): ...; will try again at <time> / next
        # session"; a record from before T-930 keeps the old wording.
        capped = row["retry_status"] is not None
        retry = "" if capped else " It is retried on the next run."
        # T-3809 (17 Nov: mood_history failed at 05:58, its fix deployed with the jobs service at 06:52, yet it stayed in
        # "Needs fixing" all day): a stopped round whose jobs service was deployed again AFTER the failure waits for its
        # next run with the new build: a warning that says so, not an incident that needs you
        finished = _when(row["finished_at"])
        redeployed = jobs_deployed_at is not None and finished is not None and jobs_deployed_at > finished \
            and observed_at < waiting_until(jobs_deployed_at, settings)
        if redeployed:
            retry += (f" A new build of the jobs service was deployed at "
                      f"{jobs_deployed_at.astimezone(IST):%d %b %H:%M} IST, after this failure: it runs again with it in "
                      f"the next after-close run; if it fails again, it needs you.")
        alert = {"severity": WARNING if advisory or waiting or redeployed else INCIDENT, "kind": "BATCH_JOB_FAILED", "advisory": advisory,
                 "job": row["job"], "session": row["session"], "plain_reason": plain_failure(row, observed_at),
                 "at": row["finished_at"], "attempts": row["attempts"], "reason": row["reason"],
                 "failure_class": row["failure_class"], "next_attempt_at": row["next_attempt_at"],
                 "retry_stopped": row["retry_stopped"],
                 "redeployed_at": jobs_deployed_at.isoformat() if redeployed else None,
                 "message": f"{row['job']} for {row['session']} ended {row['status']} after {row['attempts']} "
                            f"attempt(s): {row['reason'] or 'no reason recorded'}.{retry}"}
        if row["module"] == EVENTS_JOB and unavailable:
            alert["sources_unavailable"] = [s["source"] for s in unavailable]
        alerts.append(alert)
    events_jobs = [row["job"] for row in jobs if row["module"] == EVENTS_JOB]
    for source in unavailable:
        alerts.append({"severity": WARNING, "kind": "SOURCE_UNAVAILABLE", "job": events_jobs[0] if events_jobs else None,
                       "source": source["source"], "at": source.get("last_attempt_at"), "attempts": None,
                       "reason": source.get("error"), "last_success_at": source.get("last_success_at"),
                       "message": f"{source['source']} is {source.get('status')} ({source.get('error') or 'no error text'}); "
                                  f"last good download {source.get('last_success_at') or 'never'}."})
    route = _ban_route(events_config)
    trading = is_trading_day(today)   # G7 / audit F2: tri-state (None = calendar cannot verify today), shown as is
    loaded = ban_loaded(today) if trading is not False else None
    ban = {"session": today.isoformat(), "trading_day": trading, "loaded": loaded, "manual_load": None, "fallback": None}
    if trading and not loaded:
        ban["manual_load"] = {"method": "POST", "path": route,
                              "body": {"symbols": ["SYMBOL", "..."], "as_of": today.isoformat(), "source": "MANUAL"}}
        # D-35 (user 9 Oct 2026): today's list missing -> the previous trading day's list (ideas/ban_gate.py, last 3
        # trading days) is shown for information and stock F&O ideas are blocked; a WARNING with its label, not an
        # incident. Nothing usable stays an INCIDENT.
        try:
            ban["fallback"] = ban_fallback(today) if ban_fallback else None
        except Exception:  # noqa: BLE001 - unreadable: no fallback (fail closed)
            ban["fallback"] = None
    if trading and not loaded and ban["fallback"]:
        fb = ban["fallback"]
        alerts.append({"severity": WARNING, "kind": "FO_BAN_LIST_PREVIOUS_DAY", "job": events_jobs[0] if events_jobs else None,
                       "session": today.isoformat(), "at": observed_at.isoformat(), "attempts": None,
                       "reason": fb["label"],
                       "message": f"Today's ({today.isoformat()}) F&O ban list is not loaded yet: the {fb['label']} is "
                                  f"shown for information only, and stock F&O ideas are blocked until today's list loads "
                                  f"(index ideas unaffected). The retry timer keeps trying; today's list applies as soon as "
                                  f"it loads."})
    elif trading and not loaded:
        alerts.append({"severity": INCIDENT, "kind": "FO_BAN_LIST_NOT_LOADED", "job": events_jobs[0] if events_jobs else None,
                       "session": today.isoformat(), "at": observed_at.isoformat(), "attempts": None,
                       "reason": "no F&O ban list stored for today",
                       "message": f"Today's ({today.isoformat()}) F&O ban list was not loaded by the nightly job, so "
                                  f"ban status is unknown. Paste the NSE list into the \"Load F&O ban list\" panel on the "
                                  f"Batch page (the retry timer also keeps trying)."})
    if trading is None:
        alerts.append({"severity": WARNING, "kind": "CALENDAR_UNVERIFIED", "job": events_jobs[0] if events_jobs else None,
                       "session": today.isoformat(), "at": observed_at.isoformat(), "attempts": None,
                       "reason": "exchange calendar cannot verify today",
                       "message": f"The exchange calendar cannot verify {today.isoformat()} (no verified holiday list or "
                                  f"schedule row): unknown whether it is a trading day, so batch and ban-list "
                                  f"expectations for it are unknown, not 'none expected'."})
    if backtest_results is not None and backtest_results.get("stale"):
        # T-978: the night backtest run did not finish (laptop asleep, failed, deferred): old results are never shown
        # as current (ideas/backtest_freshness.py). A WARNING: the advisory gate blocks nothing.
        alerts.append({"severity": WARNING, "kind": "BACKTEST_RESULTS_STALE", "job": "backtest_run",
                       "session": backtest_results.get("expected_session"), "at": backtest_results.get("observed_at"),
                       "attempts": None, "reason": backtest_results.get("state"),
                       "message": backtest_results.get("message")})
    # T-1358: a deploy that changed the backtest code version leaves new entry checks without a figure until the
    # rebuild (ideas/backtest_version_watch.py); in enforce_negative those entries are not held.
    from ideas.backtest_version_watch import alert as version_alert
    if (blind := version_alert(backtest_version)) is not None:
        alerts.append(blind)
    alerts.sort(key=lambda a: (a["severity"] != INCIDENT, str(a.get("at") or "")))
    return {"observed_at": observed_at.isoformat(), "jobs": jobs, "sources": sources, "ban_list": ban,
            "alerts": alerts, "incident_count": sum(a["severity"] == INCIDENT for a in alerts),
            "warning_count": sum(a["severity"] == WARNING for a in alerts),
            "collector_incidents": incidents or [], "backtest_results": backtest_results,
            "backtest_version": backtest_version, "read_only": True}


def scheduler_jobs(now: datetime) -> dict:
    """T-1436: what the System > Health jobs card needs from the scheduler view and the state file, read-only (the
    state file is never moved): the job rows (as the Batch page), the scheduler's weekday day hold (loop
    day_hold_start_ist, first batch slot, resolved in that day's era), whether ``now`` is a trading day, and the
    advisory jobs. Raises when the view cannot be read (shared.contracts.scheduler_view fails closed; the card then
    says so)."""
    view = scheduler_view.read(now)
    today = now.astimezone(IST).date()
    return {"rows": _jobs(view, scheduler_view.load_state(view.state_file)), "now": now, "hold": view.hold(today),
            "trading_day": view.day_state(today),   # None = UNKNOWN
            "advisory": set(view.advisory)}


def ban_list_loaded(ban_store, day: date) -> bool:
    """FT-10: a list counts as loaded when the load ledger says so OR when rows are stored for that day.

    Lists stored before the `fno_ban_list_loads` ledger existed (or by a path that skipped it) have rows but no
    ledger entry; reading only the ledger raised a false "ban list not loaded" incident for a stored list."""
    if ban_store.loaded(day):
        return True
    try:
        return bool(ban_store.banned_symbols(day))
    except Exception:  # unreadable store: stay fail-closed (not loaded)
        return False


def ban_fallback(ban_store, day: date) -> dict | None:
    """D-35 (user 9 Oct 2026): the previous trading day's list shown for information while today's is missing, or
    None. The gates never use it: stock F&O ideas are blocked until today's list loads."""
    from ideas.ideas import ban_gate
    prev = ban_gate.fallback_day(ban_store, day)
    return {"as_of_date": prev.isoformat(), "label": ban_gate.previous_day_label(prev)} if prev else None


def snapshot(ban_store, operations=None, *, now: datetime | None = None, idea_connect=None, steps=None) -> dict:
    """Live snapshot from the deployed config and state files. ``steps`` (a StepTimer) times each input (T-2693)."""
    lap = steps.lap if steps is not None else (lambda _name: None)
    from market_events.repository import EventStore, data_dir, load_config

    now = now or datetime.now(timezone.utc)
    view = scheduler_view.read(now)   # T-3004: fail closed: the route then says the batch state could not be read
    events_config = load_config()
    session_today = now.astimezone(IST).date()
    lap("config")
    incidents, worker_events = [], []
    if operations is not None:
        from ideas.operations import BATCH_ALERT_EVENTS
        # T-3135: read only (live 6 Nov: batch-health 8.6 s waiting on the telemetry writer's flush); the writer thread
        # flushes every telemetry_writer.flush_seconds, so a new incident shows on the next read after it
        incidents = operations.events(BATCH_ALERT_EVENTS, limit=20, flush=False)
        worker_events = operations.events(WORKER_INCIDENT_EVENTS, limit=100, flush=False)   # T-1002
    lap("incidents")
    previous_session = view.last_session_before(session_today)
    history = minute_history_coverage(previous_session) if previous_session else {
        "session": None, "state": "UNAVAILABLE", "files_with_session": 0, "files_total": 0,
        "source": "Windows-backed minute_history archive"}
    lap("minute_history")
    state = scheduler_view.load_state(view.state_file)
    lap("state")
    try:
        from ideas import backtest_freshness
        backtest_results = backtest_freshness.current(now, view=view, state=state)
    except Exception as exc:  # noqa: BLE001 - unknown is stated, never "current"
        backtest_results = {"state": "UNAVAILABLE", "stale": True, "observed_at": now.isoformat(),
                            "message": f"Backtest results freshness unknown ({type(exc).__name__}); treat them as not current."}
    lap("backtest")
    backtest_version = None
    if idea_connect is not None:   # T-1358: only with the live idea store (its stored verdicts are counted)
        from ideas import backtest_version_watch
        backtest_version = backtest_version_watch.current_cached(idea_connect)
    lap("version")
    result = build_snapshot(settings=view, state=state,
                          events_config=events_config, source_status=EventStore(data_dir(events_config)).status(),
                          ban_loaded=lambda d: ban_list_loaded(ban_store, d), is_trading_day=view.day_state,
                          today=session_today, observed_at=now, incidents=incidents,
                          ban_fallback=lambda d: ban_fallback(ban_store, d), backtest_results=backtest_results,
                          worker_events=worker_events, backtest_version=backtest_version,
                          jobs_deployed_at=jobs_deployed_at(Path(os.environ["MARKETMIND_STATE_DIR"])
                                                            if os.environ.get("MARKETMIND_STATE_DIR") else None))
    lap("build")
    result["minute_history_data"] = history
    # T-2063: the after-close chain's own summary (its last job writes it next to the scheduler state, read-only here):
    # each job's result, when the chain ended and "the machine can close at ~HH:MM" from measured run times
    result["chain"] = scheduler_view.read_chain(view)
    lap("chain")
    return result


def _mtime(path) -> int | None:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def state_fingerprint(operations=None, ban_store=None, *, now: datetime | None = None) -> tuple:
    """What changes when a job ends (the System Jobs view builds the snapshot again only then): the scheduler state
    file, the after-close chain summary, the newest batch or worker incident, today's ban list, and the IST day.

    T-3135 (live 9-11 Nov: event_loop_blocked 2.1-2.4 s, culprit operations.py flush < state_fingerprint < the System
    views' worker): this runs on the event loop, so it reads the incident log without flushing the queued telemetry
    (that write waited on the writer thread and the SQLite write lock and froze every read of the service, monitor,
    batch-health and status alike). A new incident row is seen after the writer's next flush (flush_seconds)."""
    now = now or datetime.now(timezone.utc)
    view = scheduler_view.read(now)
    day = now.astimezone(IST).date()
    newest = None
    if operations is not None:
        from ideas.operations import BATCH_ALERT_EVENTS
        rows = operations.events((*BATCH_ALERT_EVENTS, *WORKER_INCIDENT_EVENTS), limit=1, flush=False)
        newest = rows[0].get("timestamp") if rows else None
    ban = bool(ban_store.loaded(day)) if ban_store is not None else None
    state_dir = os.environ.get("MARKETMIND_STATE_DIR")   # T-3809: a deploy of the jobs service changes the alerts
    return (day.isoformat(), _mtime(view.state_file), _mtime(view.chain_file), _mtime(scheduler_view.view_path(view.state_file)),
            newest, ban, _mtime(Path(state_dir) / "deploys.json") if state_dir else None)


def build_router(ban_store, operations=None, idea_store=None) -> APIRouter:
    router = APIRouter()

    @router.get('/api/ideas/batch-health')
    @off_loop_json   # T-2677: the body is encoded off the event loop
    async def batch_health():
        # T-2693 (in-app timing 2 Nov 17:09: 1.76 s; 2.1 s alone off-market 5 Nov): each input's time goes out as
        # Server-Timing and into the request's http_request event (steps_ms), so the slow input is named live
        from shared.observability.step_timing import SERVER_TIMING, StepTimer
        steps = StepTimer()
        try:
            body = await asyncio.to_thread(snapshot, ban_store, operations, steps=steps,
                                           idea_connect=idea_store.connect if idea_store is not None else None)
            response = await json_off_loop(body)
            steps.lap("encode")
            response.headers[SERVER_TIMING] = steps.header()
            return response
        except Exception as exc:  # config/state unreadable: say so instead of looking healthy
            return {"observed_at": datetime.now(timezone.utc).isoformat(), "jobs": [], "sources": [],
                    "ban_list": None, "incident_count": 1, "warning_count": 0, "collector_incidents": [],
                    "alerts": [{"severity": INCIDENT, "kind": "BATCH_HEALTH_UNAVAILABLE", "job": None,
                                "at": None, "attempts": None, "reason": type(exc).__name__,
                                "message": f"Batch state could not be read ({type(exc).__name__}); "
                                           "treat after-close jobs as unverified."}],
                    "read_only": True}

    return router
