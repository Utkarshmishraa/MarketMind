"""Job definitions, config loading and the exchange calendar used for sessions."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from orchestrator.session import MarketSessionEngine

IST = ZoneInfo("Asia/Kolkata")
MIA_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = MIA_ROOT / "config" / "batches.yaml"


class ConfigError(ValueError):
    pass


def resolve(path: str | Path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else MIA_ROOT / path


def _hhmm(value: str, what: str) -> time:
    try:
        hours, minutes = str(value).split(":")
        return time(int(hours), int(minutes))
    except (ValueError, TypeError) as exc:
        raise ConfigError(f"{what}: expected HH:MM, got {value!r}") from exc


@dataclass(frozen=True)
class Job:
    name: str
    module: str
    args: tuple[str, ...] = ()
    after_close_minutes: int | None = None
    at_ist: time | None = None
    trading_days_only: bool = True
    catch_up: str = "latest"
    timeout_seconds: int = 1800
    max_retries: int = 0
    require_output: bool = False   # T-252: exit 0 with nothing produced is FAILED (see batch_scheduler.result)
    kite_heavy: bool = False       # R-095: Kite REST history job; DEFERRED while the live session is open

    def due_at(self, session: date, market_close: time) -> datetime:
        if self.at_ist is not None:
            return datetime.combine(session, self.at_ist, IST)
        close = datetime.combine(session, market_close, IST)
        return close + timedelta(minutes=self.after_close_minutes or 0)

    def argv(self, session: date) -> list[str]:
        return [a.replace("{session}", session.isoformat()) for a in self.args]


@dataclass(frozen=True)
class Settings:
    state_file: Path
    calendar_file: Path
    market_close: time = time(15, 30)
    recovery_sessions: int = 5
    retry_delay_seconds: float = 60
    state_retention_days: int = 120
    live_window_start: time = time(9, 15)   # R-095: Kite-heavy jobs are deferred inside [start, end) on trading days
    live_window_end: time = time(15, 30)
    jobs: tuple[Job, ...] = field(default_factory=tuple)


def parse_config(raw: dict) -> Settings:
    settings = raw.get("settings") or {}
    jobs, names = [], set()
    for entry in raw.get("jobs") or []:
        name = str(entry.get("name") or "").strip()
        module = str(entry.get("module") or "").strip()
        if not name or not module:
            raise ConfigError(f"job needs name and module: {entry!r}")
        if name in names:
            raise ConfigError(f"duplicate job name {name}")
        names.add(name)
        schedule = entry.get("schedule") or {}
        if ("after_close_minutes" in schedule) == ("at_ist" in schedule):
            raise ConfigError(f"{name}: schedule needs exactly one of after_close_minutes / at_ist")
        catch_up = str(entry.get("catch_up") or "latest")
        if catch_up not in ("each", "latest"):
            raise ConfigError(f"{name}: catch_up must be 'each' or 'latest'")
        jobs.append(Job(name=name, module=module, args=tuple(str(a) for a in entry.get("args") or []),
                        after_close_minutes=int(schedule["after_close_minutes"]) if "after_close_minutes" in schedule else None,
                        at_ist=_hhmm(schedule["at_ist"], name) if "at_ist" in schedule else None,
                        trading_days_only=bool(entry.get("trading_days_only", True)), catch_up=catch_up,
                        timeout_seconds=int(entry.get("timeout_seconds", 1800)),
                        max_retries=max(0, int(entry.get("max_retries", 0))),
                        require_output=bool(entry.get("require_output", False)),
                        kite_heavy=bool(entry.get("kite_heavy", False))))
    state = os.getenv("BATCH_SCHEDULER_STATE") or settings.get("state_file") or "orchestrator/data/batch_scheduler/state.json"
    return Settings(state_file=resolve(state),
                    calendar_file=resolve(settings.get("calendar_file") or "config/market_calendar.json"),
                    market_close=_hhmm(settings.get("market_close_ist", "15:30"), "market_close_ist"),
                    recovery_sessions=max(1, int(settings.get("recovery_sessions", 5))),
                    retry_delay_seconds=float(settings.get("retry_delay_seconds", 60)),
                    state_retention_days=int(settings.get("state_retention_days", 120)),
                    live_window_start=_hhmm(settings.get("live_window_start_ist", "09:15"), "live_window_start_ist"),
                    live_window_end=_hhmm(settings.get("live_window_end_ist", "15:30"), "live_window_end_ist"),
                    jobs=tuple(jobs))


def load_settings(path: Path | str | None = None) -> Settings:
    try:
        with open(path or os.getenv("BATCH_SCHEDULER_CONFIG") or CONFIG_PATH, encoding="utf-8") as handle:
            return parse_config(yaml.safe_load(handle) or {})
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(str(exc)) from exc


class ExchangeCalendar:
    """Trading days from the NSE holiday calendar (orchestrator.session.MarketSessionEngine).
    A year without a verified calendar yields no trading days, so nothing runs on guessed dates."""

    def __init__(self, calendar_file: Path):
        self.engine = MarketSessionEngine(calendar_file)

    def is_trading_day(self, day: date) -> bool:
        return self.engine.is_market_open_today(day)

    def verified(self, day: date) -> bool:
        return self.engine.calendar_verified(day)

    def recent_days(self, today: date, count: int, trading_only: bool, lookback_days: int = 30) -> list[date]:
        """Up to `count` days ending at `today` (inclusive), oldest first."""
        days, cursor = [], today
        while len(days) < count and (today - cursor).days <= lookback_days + count * 2:
            if not trading_only or self.is_trading_day(cursor):
                days.append(cursor)
            cursor -= timedelta(days=1)
        return sorted(days)
