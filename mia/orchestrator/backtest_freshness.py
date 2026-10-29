"""T-978: are the backtest results (the gate cache the shadow backtest verdict reads) current?

The backtest jobs run in the after-close chain of each session (T-2063, config/batches.yaml: backtest_fetch,
backtest_run and backtest_certify right after the evening jobs); a machine that was off after the close has OLD results
in the morning. This module states that plainly instead of letting the Desk and the Operations page treat old results
as current:

- ``expected_session``: the newest trading session whose after-close run must have finished by now: by the next
  market-day hold after backtest_run's due time (08:45 IST the next session morning; T-2063: the chain's length
  varies, the morning is the deadline that matters), or its due time plus its time limit when no hold is near;
- ``covered_through``: the last session the newest COMPLETE gate run can include
  (orchestrator.ideas.backtest_gate.covered_through, the same rule the gate verdict uses);
- state CURRENT (covered_through >= expected_session), STALE (older, with the plain sentence "Backtest results are
  from <date>; the after-close run did not finish") or UNAVAILABLE (no gate cache / unreadable: never shown as current).

T-1738 (audit 24 Oct, docs/designs/backtest-data-freshness.md P1): the run date alone said "current through Fri 23 Oct"
while the index 5-minute bars and the option ladder stopped at Thu 22 Oct. The gate run now leaves a record of which
session each data layer holds (replay_lab.backtest.coverage, ``data_coverage``). ``covered_through`` is then the
older of the run rule and the newest session the data holds, and a run whose layers do not all hold that session (or
whose newest session is short) is PARTIAL (stale) with one plain line, e.g. "Fri 23 Oct for stock daily bars; index
5-minute bars and option prices only to Thu 22 Oct". A run without the record keeps the run rule, saying so. Gates
warn, the owner decides: no verdict changes here.

Read-only: it opens the gate cache read-only and the scheduler state file; it never runs a job or changes a verdict.
"""
from __future__ import annotations

import threading
import time as clock
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

CURRENT, STALE, UNAVAILABLE, NOT_SCHEDULED, PARTIAL = "CURRENT", "STALE", "UNAVAILABLE", "NOT_SCHEDULED", "PARTIAL"
RUN_JOB = "backtest_run"
NIGHT_JOBS = ("backtest_fetch", "backtest_run", "backtest_certify")
_CACHE_SECONDS = 60
# T-2079 (27 Oct: a run whose every layer holds the newest session, with 7 stock series 1-3 bars short of 75, read
# "not current" on the Desk): up to this many short series in the newest session the results are current with a note
# (state PARTIAL, stale False); more, or a layer that stops before the newest session, is PARTIAL and not current.
# UNCALIBRATED (settings_registry code_constants).
PARTIAL_CURRENT_MAX_SHORT_SERIES = 10
_cache: dict = {"at": 0.0, "value": None}
_lock = threading.Lock()


def day_text(day: date, year: bool = True) -> str:
    return f"{day:%a} {day.day} {day:%b %Y}" if year else f"{day:%a} {day.day} {day:%b}"


def expected_session(settings, now: datetime, is_trading_day: Callable[[date], bool | None]) -> date | None:
    """Newest trading session whose night backtest run should be finished at ``now`` (None: no such job / session).
    G7 (time-awareness audit F2): ``is_trading_day`` is the tri-state calendar answer (ExchangeCalendar.is_trading_day); a day
    the calendar cannot verify (None) counts as a possible session (fail closed: a missing run reads not current,
    never "no batch expected")."""
    from batch_scheduler.jobs import IST, night_hold_starts
    job = next((j for j in settings.jobs if j.name == RUN_JOB), None)
    if job is None:
        return None
    day = now.astimezone(IST).date()
    for _ in range(30):
        if is_trading_day(day) is not False:
            due = job.due_at(day, settings.close_on(day))
            holds = night_hold_starts(settings, due, due + timedelta(days=5), is_trading_day)
            ready = holds[0] if holds else due + timedelta(seconds=job.timeout_seconds)
            if ready <= now:
                return day
        day -= timedelta(days=1)
    return None


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _short_day(iso: str) -> str:
    return day_text(date.fromisoformat(iso), year=False)


def data_line(record: dict | None) -> tuple[str | None, list[dict]]:
    """(plain line, the layers that are behind or short) from a gate run's data coverage record; (None, []) when every
    layer holds the newest session in full."""
    layers = (record or {}).get("layers") or {}
    newest = (record or {}).get("newest_session")
    if not newest:
        return None, []
    held: dict[str, list[str]] = {}
    lagging, short = [], []
    for name, layer in layers.items():
        as_of = layer.get("as_of_session")
        if not as_of:
            continue
        held.setdefault(as_of, []).append(layer.get("label") or name)
        partial = [r for r in (layer.get("partial") or {}).get("series") or [] if r.get("session") == newest]
        if as_of < newest or partial:
            lagging.append({"layer": name, "label": layer.get("label") or name, "as_of_session": as_of,
                            "short_session": newest if partial else None, "short_series": partial})
        if partial:
            first = partial[0]
            more = f" and {len(partial) - 1} more" if len(partial) > 1 else ""
            short.append(f"{layer.get('label') or name} of {_short_day(newest)} are short ({first['symbol']} "
                         f"{first['bars']} of {first['expected']} bars{more})")
    if not lagging:
        return None, []
    parts = []
    if held.get(newest):
        parts.append(f"{_short_day(newest)} for {_join(held[newest])}")
    for day in sorted((d for d in held if d < newest), reverse=True):
        parts.append(f"{_join(held[day])} only to {_short_day(day)}")
    return "; ".join(parts + short), lagging


def coverage_for(run: dict | None, record: dict | None) -> dict | None:
    """The coverage record if it was written by ``run`` (written after that gate run started), else None. T-2148: a
    record of the after-close chain's data_coverage job describes the data on disk, not a gate run: never used here."""
    if not run or not record or not record.get("written_at") or not run.get("started_at"):
        return None
    from replay_lab.backtest.coverage import SOURCE_DATA_JOBS
    if record.get("source") == SOURCE_DATA_JOBS:
        return None
    try:
        written = datetime.fromisoformat(str(record["written_at"]).replace("Z", "+00:00"))
        started = datetime.fromisoformat(str(run["started_at"]).replace("Z", "+00:00"))
    except ValueError:
        return None
    return record if written >= started else None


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
           state: dict | None = None, cache_error: str | None = None, coverage: dict | None = None) -> dict:
    """Pure verdict from the gate cache's newest runs, the data coverage record of the newest complete run (T-1738)
    and the scheduler state."""
    from orchestrator.ideas.backtest_gate import covered_through
    covered = covered_through(latest_complete) if latest_complete else None
    record = coverage_for(latest_complete, coverage)
    data_newest = (record or {}).get("newest_session")
    run_covered = covered
    if covered and data_newest and data_newest < covered:
        covered = data_newest            # the run cannot cover a session its data does not hold
    line, lagging = data_line(record)
    detail = _night_detail(state or {}, expected)
    base = {"observed_at": now.isoformat(), "expected_session": expected.isoformat() if expected else None,
            "covered_through": covered, "run_covered_through": run_covered,
            "run_finished_at": (latest_complete or {}).get("finished_at"),
            "run_id": (latest_complete or {}).get("run_id"), "night_jobs": detail,
            "data_coverage": ({"newest_session": data_newest, "as_of_session": record.get("as_of_session"),
                               "line": line, "behind": lagging,
                               "layers": {k: {"label": v.get("label"), "as_of_session": v.get("as_of_session"),
                                              "newest_session": v.get("newest_session"),
                                              "behind": (v.get("behind") or {}).get("count"),
                                              "partial": (v.get("partial") or {}).get("count"),
                                              "sources": {n: src.get("newest_session")
                                                          for n, src in (v.get("sources") or {}).items()}}
                                          for k, v in (record.get("layers") or {}).items()}}
                              if record else None),
            "source": "gate cache (backtest_run --gate) + data coverage record + batch scheduler state"}
    if latest_any and latest_any.get("status") == "RUNNING":
        base["running_since"] = latest_any.get("started_at")
    if cache_error or not covered:
        why = cache_error or "no complete backtest run in the gate cache"
        return {**base, "state": UNAVAILABLE, "stale": True,
                "message": f"Backtest results unavailable: {why}. Backtest evidence on ideas is not current."}
    if expected is None or covered >= expected.isoformat():
        if line:
            short = sorted({r["symbol"] for lag in lagging for r in lag.get("short_series") or []})
            minor = (all(lag.get("as_of_session") == data_newest for lag in lagging)
                     and len(short) <= PARTIAL_CURRENT_MAX_SHORT_SERIES)
            base["partial_series"] = {"symbols": short, "count": len(short), "layers": [lag["label"] for lag in lagging],
                                      "minor": minor}
            if minor:   # T-2079: every layer holds the newest session; a few series a few bars short
                through = day_text(date.fromisoformat(covered))
                return {**base, "state": PARTIAL, "stale": False,
                        "message": f"Backtest results are current (through {through}); {len(short)} "
                                   f"{'series is' if len(short) == 1 else 'series are'} a few bars short: {line}."}
            message = f"Backtest results are partial: {line}."
            if detail:
                message += f" Night jobs: {detail}."
            return {**base, "state": PARTIAL, "stale": True, "message": message}
        unrecorded = "" if record else " Which session each data layer holds was not recorded by this run."
        through = day_text(date.fromisoformat(covered))
        return {**base, "state": CURRENT, "stale": False,
                "message": f"Backtest results are current (through {through}).{unrecorded}"}
    if run_covered and expected and run_covered >= expected.isoformat():
        message = (f"Backtest results hold data only to {day_text(date.fromisoformat(covered))}: the data for "
                   f"{day_text(expected)} did not reach the backtest" + (f" ({line})." if line else "."))
    else:
        message = (f"Backtest results are from {day_text(date.fromisoformat(covered))}; the after-close run did not finish "
                   f"(expected results through {day_text(expected)}).")
    if base.get("running_since"):
        message += " A backtest run is in progress now."
    if detail:
        message += f" Night jobs: {detail}."
    return {**base, "state": STALE, "stale": True, "message": message}


def current(now: datetime | None = None, *, settings=None, state: dict | None = None,
            is_trading_day: Callable[[date], bool | None] | None = None) -> dict:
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
    latest_complete = latest_any = coverage = None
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
            from replay_lab.backtest import coverage as data_coverage
            coverage = data_coverage.read(data_coverage.path(root, config))
    except Exception as exc:  # noqa: BLE001 - unreadable cache: UNAVAILABLE with the reason, never "current"
        cache_error = f"gate cache unreadable ({type(exc).__name__})"
    verdict = assess(now=now, expected=expected_session(settings, now, is_trading_day), latest_complete=latest_complete,
                     latest_any=latest_any, state=state, cache_error=cache_error, coverage=coverage)
    verdict["rules"] = rules_status(now)
    return verdict


def rebuild_eta(progress: dict | None) -> str | None:
    """T-2079: when a running rebuild should finish (ISO), from its progress file (stale_check.rebuild_progress: started_at,
    updated_at and done/total of the F&O and equity passes) at the pace so far; None before the first progress line."""
    if not progress:
        return None
    parts = [p for p in (progress.get("fo"), progress.get("equity")) if isinstance(p, dict)]
    done = sum(int(p.get("done") or 0) for p in parts)
    total = sum(int(p.get("total") or 0) for p in parts)
    try:
        started = datetime.fromisoformat(str(progress["started_at"]).replace("Z", "+00:00"))
        updated = datetime.fromisoformat(str(progress["updated_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return None
    if done <= 0 or total <= 0 or updated <= started:
        return None
    left = (updated - started).total_seconds() / done * max(0, total - done)
    return (updated + timedelta(seconds=left)).isoformat()


def rules_status(now: datetime | None = None) -> dict:
    """T-2079: were the results built for the rules this code runs ("CURRENT"), or did the rules change since the last
    run ("CHANGED", with the rebuild's progress and finish estimate while one runs)? "UNKNOWN" when unreadable. Read-only."""
    try:
        st = version_status()
    except Exception as exc:  # noqa: BLE001 - unreadable cache / config: stated, never "current"
        return {"state": "UNKNOWN", "reason": f"rules version unreadable ({type(exc).__name__})"}
    if st.get("state") == "CURRENT":
        return {"state": "CURRENT"}
    progress = st.get("rebuild") if isinstance(st.get("rebuild"), dict) and st["rebuild"].get("state") == "RUNNING" else None
    rebuild = None
    if progress:
        parts = [p for p in (progress.get("fo"), progress.get("equity")) if isinstance(p, dict)]
        rebuild = {"started_at": progress.get("started_at"), "done": sum(int(p.get("done") or 0) for p in parts),
                   "total": sum(int(p.get("total") or 0) for p in parts), "eta": rebuild_eta(progress)}
    return {"state": "CHANGED", "built_for": st.get("built_for"), "finished_at": st.get("finished_at"),
            "changed": st.get("changed"), "rebuild": rebuild}


def coverage_record() -> tuple[Path | None, dict | None, str | None]:
    """T-2124 (System > Data collection): (data root, the newest data coverage record, why it is missing), read-only.
    The record is written after the day's data jobs (the chain's data_coverage job, T-2148) and by the gate run
    (replay_lab.backtest.coverage); it holds each layer's recent sessions."""
    try:
        from replay_lab.backtest import coverage as data_coverage, data_root, load_config
        config = load_config()
        root = data_root(config)
        if root is None:
            return None, None, "no backtest data folder on this machine"
        record = data_coverage.read(data_coverage.path(root, config))
        return root, record, None if record else "no data coverage record yet (the after-close chain's data_coverage job writes it)"
    except Exception as exc:  # noqa: BLE001 - unreadable config / record: stated, never "healthy"
        return None, None, f"data coverage record unreadable ({type(exc).__name__})"


def night_session(now: datetime) -> date | None:
    """T-2124: the newest session the night data jobs must hold by ``now`` (``expected_session``), None when unknown."""
    try:
        from batch_scheduler.jobs import ExchangeCalendar, load_settings
        settings = load_settings()
        return expected_session(settings, now, ExchangeCalendar(settings.calendar_file).is_trading_day)
    except Exception:  # noqa: BLE001 - config unreadable: the caller falls back to the newest closed session
        return None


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
