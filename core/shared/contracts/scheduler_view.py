"""T-3004: the scheduler view file, the one contract between the jobs container and the ideas service's batch reads.

The jobs loop (``jobs.scheduler_view.write``, every tick, rewritten only when its content changes) writes what the
System > Health jobs card, the Batch page and the backtest freshness line need from the deployed batch config, as
plain data beside the batch state file (``scheduler-view.json``): the job list, the advisory jobs, each day's
trading-day answer and loop day hold over a window around today, the moment each session's night backtest run must
have finished (``backtest_ready``), the paths of the state file and the after-close chain summary, and the sha256 of the
batch config it was built from. The ideas service reads it here and never imports the jobs package (T-3004, T-3377).

The reader fails closed (``SchedulerViewError`` with its code): no file, an unreadable file, another schema or another
batch config than the one deployed, or a view whose days do not hold today. Callers then say "job state could not be
read", never "healthy". A day outside the written window is UNKNOWN (None), never a holiday.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from config_cache import load_yaml, memo_by_stat
from shared.data_dirs import MIA_ROOT

SCHEMA = 1
FILE_NAME = "scheduler-view.json"
IST = ZoneInfo("Asia/Kolkata")
TEXT = {
    "NO_VIEW": "no scheduler view file (the jobs container writes it)",
    "VIEW_UNREADABLE": "the scheduler view file could not be read",
    "VIEW_VERSION_MISMATCH": "the scheduler view was written for another batch config or file schema",
    "VIEW_STALE": "the scheduler view does not cover today (the jobs container is not writing it)",
}


class SchedulerViewError(Exception):
    def __init__(self, code: str, detail: str = ""):
        self.code, self.detail = code, detail
        super().__init__(f"{TEXT[code]}{f' ({detail})' if detail else ''}")


def config_path() -> Path:
    """config/batches.yaml (env BATCH_SCHEDULER_CONFIG overrides), the file jobs.jobs.load_settings reads."""
    return Path(os.getenv("BATCH_SCHEDULER_CONFIG") or MIA_ROOT / "config" / "batches.yaml")


def _resolve(path: str | Path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else MIA_ROOT / path


def state_path(config: Path | None = None) -> Path:
    """The batch state file: env BATCH_SCHEDULER_STATE, else the config's settings.state_file (as jobs.jobs resolves it)."""
    env = os.getenv("BATCH_SCHEDULER_STATE")
    if env:
        return _resolve(env)
    raw = load_yaml(config or config_path()) or {}
    value = (raw.get("settings") or {}).get("state_file")
    if not value:
        raise SchedulerViewError("NO_VIEW", "config/batches.yaml names no settings.state_file")
    return _resolve(value)


def view_path(state_file: Path | str) -> Path:
    return Path(state_file).parent / FILE_NAME


def file_digest(path: Path | str) -> str:
    return sha256(Path(path).read_bytes()).hexdigest()


def _hhmm(value: str | None) -> time | None:
    return time.fromisoformat(value) if value else None


@dataclass(frozen=True)
class JobRow:
    name: str
    module: str
    max_retries: int
    timeout_seconds: int


@dataclass(frozen=True)
class View:
    jobs: tuple[JobRow, ...]
    advisory: frozenset[str]
    days: dict[date, dict]
    backtest_ready: dict[date, datetime] | None   # None: no backtest_run job on this machine
    state_file: Path
    chain_file: Path

    def day_state(self, day: date) -> bool | None:
        """The shared.session tri-state answer the writer recorded; a day outside the window is UNKNOWN (None)."""
        row = self.days.get(day)
        return None if row is None else row.get("trading_day")

    def hold(self, day: date) -> tuple[time, time] | None:
        """(loop day hold start, first batch slot) of ``day``; None when that day has no batch slot."""
        row = self.days.get(day) or {}
        pair = row.get("hold")
        return (_hhmm(pair[0]), _hhmm(pair[1])) if pair else None

    def last_session_before(self, before: date) -> date | None:
        """The newest verified trading day before ``before`` inside the window, or None."""
        found = [d for d, r in self.days.items() if d < before and r.get("trading_day") is True]
        return max(found) if found else None

    def expected_backtest_session(self, now: datetime) -> date | None:
        """The newest session whose night backtest run must have finished by ``now`` (the writer's ready moments; a
        day the calendar cannot verify counts as a possible session, so a missing run reads not current)."""
        if not self.backtest_ready:
            return None
        ready = [d for d, at in self.backtest_ready.items() if at <= now]
        return max(ready) if ready else None


def _parse(raw: bytes, config_digest: str, state_file: Path) -> View:
    try:
        record = json.loads(raw)
    except ValueError as exc:
        raise SchedulerViewError("VIEW_UNREADABLE", type(exc).__name__) from exc
    return from_record(record, config_digest, state_file)


def from_record(record: Any, config_digest: str, state_file: Path) -> View:
    """The View of one written record; SchedulerViewError when it is not this schema / this batch config."""
    if not isinstance(record, dict):
        raise SchedulerViewError("VIEW_UNREADABLE", "not a mapping")
    if record.get("schema") != SCHEMA or record.get("config_sha256") != config_digest:
        raise SchedulerViewError("VIEW_VERSION_MISMATCH")
    try:
        ready = record.get("backtest_ready")
        return View(
            jobs=tuple(JobRow(str(j["name"]), str(j["module"]), int(j["max_retries"]), int(j["timeout_seconds"]))
                       for j in record["jobs"]),
            advisory=frozenset(record.get("advisory") or ()),
            days={date.fromisoformat(k): v for k, v in record["days"].items()},
            backtest_ready=None if ready is None else {date.fromisoformat(k): datetime.fromisoformat(v)
                                                       for k, v in ready.items()},
            state_file=state_file, chain_file=Path(record["chain_file"]))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise SchedulerViewError("VIEW_UNREADABLE", type(exc).__name__) from exc


def read(now: datetime) -> View:
    """The deployed scheduler view, fail closed (SchedulerViewError); parsed once per file state."""
    config = config_path()
    try:
        state_file = state_path(config)
        config_digest = memo_by_stat(f"scheduler_view.config|{config}", [config], lambda: file_digest(config))
    except OSError as exc:
        raise SchedulerViewError("VIEW_VERSION_MISMATCH", f"batch config unreadable: {type(exc).__name__}") from exc
    path = view_path(state_file)
    if not path.is_file():
        raise SchedulerViewError("NO_VIEW", f"none at {path}")

    def parse() -> View:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise SchedulerViewError("VIEW_UNREADABLE", type(exc).__name__) from exc
        return _parse(raw, config_digest, state_file)
    view = memo_by_stat(f"scheduler_view.view|{path}|{config_digest}", [path], parse)
    if now.astimezone(IST).date() not in view.days:
        raise SchedulerViewError("VIEW_STALE", f"written for {min(view.days, default='-')}..{max(view.days, default='-')}")
    return view


def load_state(path: Path | str) -> dict[str, Any]:
    """The batch state file, read only (never moved): a missing or invalid file is an empty state, as the runner's own
    read-only load (jobs.runner.StateStore.load(quarantine=False))."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", 1)
    data.setdefault("jobs", {})
    return data


def read_chain(view: View) -> dict | None:
    """The newest after-close chain summary (jobs.chain writes it), read only; None when missing or unreadable."""
    try:
        data = json.loads(view.chain_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def window(today: date, back_days: int, ahead_days: int) -> list[date]:
    """The days a view holds around ``today`` (the writer's window; the reader only checks today is inside)."""
    return [today + timedelta(days=offset) for offset in range(-back_days, ahead_days + 1)]
