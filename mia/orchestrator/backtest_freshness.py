"""T-978: are the backtest results (the gate cache the shadow backtest verdict reads) current?

The backtest jobs moved to the night after each session (config/batches.yaml backtest_fetch 01:30, backtest_run and
backtest_certify 02:00 IST, {for: previous_session}); the owner does not want a wake task (17 Oct 2026), so a laptop
that slept through the night has OLD results in the morning. This module states that plainly instead of letting the
Desk and the Operations page treat old results as current:

- ``expected_session``: the newest trading session whose night run should have finished by now (backtest_run's due
  time plus its time limit, e.g. 04:00 IST the morning after the session);
- ``covered_through``: the last session the newest COMPLETE gate run can include
  (orchestrator.ideas.backtest_gate.covered_through, the same rule the gate verdict uses);
- state CURRENT (covered_through >= expected_session), STALE (older, with the plain sentence "Backtest results are
  from <date>; last night's run did not finish") or UNAVAILABLE (no gate cache / unreadable: never shown as current).

Read-only: it opens the gate cache read-only and the scheduler state file; it never runs a job or changes a verdict.
"""
from __future__ import annotations

import threading
import time as clock
from datetime import date, datetime, timedelta, timezone
from typing import Callable

CURRENT, STALE, UNAVAILABLE, NOT_SCHEDULED = "CURRENT", "STALE", "UNAVAILABLE", "NOT_SCHEDULED"
RUN_JOB = "backtest_run"
NIGHT_JOBS = ("backtest_fetch", "backtest_run", "backtest_certify")
_CACHE_SECONDS = 60
_cache: dict = {"at": 0.0, "value": None}
_lock = threading.Lock()


def day_text(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b %Y}"


def expected_session(settings, now: datetime, is_trading_day: Callable[[date], bool]) -> date | None:
    """Newest trading session whose night backtest run should be finished at ``now`` (None: no such job / session)."""
    from batch_scheduler.jobs import IST
    job = next((j for j in settings.jobs if j.name == RUN_JOB), None)
    if job is None:
        return None
    day = now.astimezone(IST).date()
    for _ in range(30):
        if is_trading_day(day):
            ready = job.due_at(day, settings.close_on(day)) + timedelta(seconds=job.timeout_seconds)
            if ready <= now:
                return day
        day -= timedelta(days=1)
    return None


def _night_detail(state: dict, session: date | None) -> str | None:
    """What the scheduler recorded for the night jobs of ``session`` (plain words), or None."""
    if session is None:
        return None
    parts = []
    for name in NIGHT_JOBS:
        record = ((state.get("jobs") or {}).get(name) or {}).get(session.isoformat())
        if record:
            status = record.get("status") or "?"
            why = record.get("reason") or record.get("retry_status")
            parts.append(f"{name} {status}" + (f" ({why})" if why and status != "SUCCESS" else ""))
    if not parts:
        return f"no night job ran for {day_text(session)} yet (the PC may have been asleep or off)"
    return "; ".join(parts)


def assess(*, now: datetime, expected: date | None, latest_complete: dict | None, latest_any: dict | None,
           state: dict | None = None, cache_error: str | None = None) -> dict:
    """Pure verdict from the gate cache's newest runs and the scheduler state."""
    from orchestrator.ideas.backtest_gate import covered_through
    covered = covered_through(latest_complete) if latest_complete else None
    detail = _night_detail(state or {}, expected)
    base = {"observed_at": now.isoformat(), "expected_session": expected.isoformat() if expected else None,
            "covered_through": covered, "run_finished_at": (latest_complete or {}).get("finished_at"),
            "run_id": (latest_complete or {}).get("run_id"), "night_jobs": detail,
            "source": "gate cache (backtest_run --gate) + batch scheduler state"}
    if latest_any and latest_any.get("status") == "RUNNING":
        base["running_since"] = latest_any.get("started_at")
    if cache_error or not covered:
        why = cache_error or "no complete backtest run in the gate cache"
        return {**base, "state": UNAVAILABLE, "stale": True,
                "message": f"Backtest results unavailable: {why}. Backtest evidence on ideas is not current."}
    if expected is None or covered >= expected.isoformat():
        return {**base, "state": CURRENT, "stale": False,
                "message": f"Backtest results are current (through {day_text(date.fromisoformat(covered))})."}
    message = (f"Backtest results are from {day_text(date.fromisoformat(covered))}; last night's run did not finish "
               f"(expected results through {day_text(expected)}).")
    if base.get("running_since"):
        message += " A backtest run is in progress now."
    if detail:
        message += f" Night jobs: {detail}."
    return {**base, "state": STALE, "stale": True, "message": message}


def current(now: datetime | None = None, *, settings=None, state: dict | None = None,
            is_trading_day: Callable[[date], bool] | None = None) -> dict:
    """Live verdict from the deployed config, gate cache and scheduler state."""
    from batch_scheduler.jobs import ExchangeCalendar, load_settings
    from batch_scheduler.runner import StateStore
    now = now or datetime.now(timezone.utc)
    settings = settings or load_settings()
    if not any(j.name == RUN_JOB for j in settings.jobs):
        return {"state": NOT_SCHEDULED, "stale": False, "observed_at": now.isoformat(),
                "message": f"No {RUN_JOB} job is scheduled on this machine (config/batches.yaml)."}
    if is_trading_day is None:
        is_trading_day = ExchangeCalendar(settings.calendar_file).is_trading_day
    if state is None:
        state = StateStore(settings.state_file).load(quarantine=False)
    latest_complete = latest_any = None
    cache_error = None
    try:
        from replay_lab.backtest import data_root, gate_store, load_config
        config = load_config()
        root = data_root(config)
        path = gate_store.store_path(root, config) if root is not None else None
        if path is None or not path.is_file():
            cache_error = f"no gate cache at {path or 'any configured data root'}"
        else:
            reader = gate_store.GateStore(path, read_only=True)
            latest_complete, latest_any = reader.latest_run("COMPLETE"), reader.latest_run(None)
    except Exception as exc:  # noqa: BLE001 - unreadable cache: UNAVAILABLE with the reason, never "current"
        cache_error = f"gate cache unreadable ({type(exc).__name__})"
    return assess(now=now, expected=expected_session(settings, now, is_trading_day), latest_complete=latest_complete,
                  latest_any=latest_any, state=state, cache_error=cache_error)


def version_status() -> dict:
    """T-1358: CURRENT / STALE: is the newest complete gate run built for the config version this code computes
    (replay_lab.backtest.stale_check.status, read-only)."""
    from replay_lab.backtest import stale_check
    return stale_check.status()


def current_cached(now: datetime | None = None) -> dict:
    """``current()`` at most once a minute (the Desk polls the day policy every 5 min, every open tab)."""
    with _lock:
        if _cache["value"] is not None and clock.monotonic() - _cache["at"] < _CACHE_SECONDS and now is None:
            return dict(_cache["value"])
    try:
        value = current(now)
    except Exception as exc:  # noqa: BLE001 - config / state unreadable: stated, never "current"
        value = {"state": UNAVAILABLE, "stale": True, "observed_at": (now or datetime.now(timezone.utc)).isoformat(),
                 "message": f"Backtest results freshness unknown ({type(exc).__name__}); treat them as not current."}
    with _lock:
        _cache.update(at=clock.monotonic(), value=value)
    return dict(value)
