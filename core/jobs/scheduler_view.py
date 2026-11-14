"""T-3004: the jobs container writes the scheduler view (shared.contracts.scheduler_view) beside the batch state file.

The ideas service's batch reads (System > Health jobs card, the Batch page, the backtest freshness line) need the job
list, the advisory jobs, each day's trading-day answer and loop day hold, and when each session's night backtest run
must have finished. Those come from this package's config parsing and night-hold rules, so the jobs loop writes them
as plain data every tick (rewritten only when the content changes) and the ideas service reads the file, never this
package. Read-only of everything else; it never runs a job.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from shared.contracts import scheduler_view as contract
from jobs.jobs import IST, ExchangeCalendar, Settings, load_settings, night_hold_starts

RUN_JOB = "backtest_run"
# The window of days the view holds: the freshness line looks back up to 30 days for the newest finished night run
# (BACK_DAYS covers it with margin); AHEAD_DAYS keeps a view readable while the loop rests overnight or over a weekend.
BACK_DAYS = 35
AHEAD_DAYS = 7


def backtest_ready_at(settings: Settings, day: date, is_trading_day) -> datetime | None:
    """When ``day``'s night backtest run must have finished: the next market-day hold after its due time (the morning
    is the deadline), or its due time plus its time limit when no hold is near. None on a day that is no session
    (an UNKNOWN day counts as a possible session: fail closed) or without a backtest_run job."""
    job = next((j for j in settings.jobs if j.name == RUN_JOB), None)
    if job is None or is_trading_day(day) is False:
        return None
    due = job.due_at(day, settings.close_on(day))
    holds = night_hold_starts(settings, due, due + timedelta(days=5), is_trading_day)
    return holds[0] if holds else due + timedelta(seconds=job.timeout_seconds)


def build(settings: Settings, today: date, *, config_digest: str, advisory: set[str] | frozenset[str],
          loop=None, is_trading_day=None) -> dict:
    """The view's content for ``today`` (pure apart from the session schedule shared.session reads).
    ``is_trading_day``: the tri-state calendar answer (default: the configured calendar's, ExchangeCalendar)."""
    answer = is_trading_day or ExchangeCalendar(settings.calendar_file).is_trading_day
    days, ready = {}, {}
    scheduled = any(j.name == RUN_JOB for j in settings.jobs)
    for day in contract.window(today, BACK_DAYS, AHEAD_DAYS):
        hold = None
        if loop is not None:
            slots = loop.on(day)
            if slots.batch_slots:
                hold = [slots.day_hold_start.isoformat(timespec="minutes"),
                        slots.batch_slots[0].isoformat(timespec="minutes")]
        days[day.isoformat()] = {"trading_day": answer(day), "hold": hold}
        at = backtest_ready_at(settings, day, answer) if scheduled else None
        if at is not None:
            ready[day.isoformat()] = at.isoformat()
    from jobs import chain
    return {"schema": contract.SCHEMA, "config_sha256": config_digest, "for_day": today.isoformat(),
            "jobs": [{"name": j.name, "module": j.module, "max_retries": j.max_retries,
                      "timeout_seconds": j.timeout_seconds} for j in settings.jobs],
            "advisory": sorted(advisory), "days": days, "backtest_ready": ready if scheduled else None,
            "chain_file": str(chain.chain_dir(settings) / "latest.json")}


def write(now: datetime | None = None, config: Path | None = None) -> Path:
    """Write the view for today beside the batch state file (atomic replace; untouched when the content is the same)."""
    from jobs.runner import advisory_jobs
    config = config or contract.config_path()
    settings = load_settings(config)
    today = (now or datetime.now(IST)).astimezone(IST).date()
    body = json.dumps(build(settings, today, config_digest=contract.file_digest(config), advisory=advisory_jobs(),
                            loop=settings.loop), sort_keys=True, indent=1)
    path = contract.view_path(settings.state_file)
    try:
        if path.read_text(encoding="utf-8") == body:
            return path
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, path)
    return path


def view_of(settings: Settings, today: date, advisory: set[str] | frozenset[str] = frozenset(),
            is_trading_day=None) -> contract.View:
    """The reader's View of what ``write`` would write for ``today`` (no file): the jobs side's own checks and tests."""
    record = build(settings, today, config_digest="-", advisory=advisory, loop=settings.loop,
                   is_trading_day=is_trading_day)
    return contract.from_record(json.loads(json.dumps(record)), "-", Path(settings.state_file))
