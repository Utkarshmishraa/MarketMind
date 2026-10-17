"""Job definitions, config loading and the exchange calendar used for sessions."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

import market_schedule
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
    # T-930: exit codes this job uses for "configuration / missing input" (a retry cannot fix them): stop at once.
    config_error_exit_codes: tuple[int, ...] = ()

    def due_at(self, session: date, market_close: time) -> datetime:
        if self.at_ist is not None:
            return datetime.combine(session, self.at_ist, IST)
        close = datetime.combine(session, market_close, IST)
        return close + timedelta(minutes=self.after_close_minutes or 0)

    def argv(self, session: date) -> list[str]:
        return [a.replace("{session}", session.isoformat()) for a in self.args]


# T-360: defaults are schedule anchors (config/session_schedule.yaml), never clock literals: the cash-market close
# (15:30 in both eras so far) and the F&O close (15:40 since 3 Aug 2026, 15:30 before).
DEFAULT_CLOSE_SPEC = "CM_NONCAS.close"
DEFAULT_LIVE_END_SPEC = "FO.close"


@dataclass(frozen=True)
class Settings:
    state_file: Path
    calendar_file: Path
    market_close: time | None = None        # fixed HH:MM override; None = schedule anchor DEFAULT_CLOSE_SPEC (T-360)
    recovery_sessions: int = 20
    retry_delay_seconds: float = 60
    state_retention_days: int = 120
    live_window_start: time = time(9, 15)   # R-095: Kite-heavy jobs are deferred inside [start, end) on trading days
    live_window_end: time | None = None     # fixed HH:MM override; None = schedule anchor DEFAULT_LIVE_END_SPEC (T-360)
    jobs: tuple[Job, ...] = field(default_factory=tuple)
    # T-360: a schedule anchor such as "FO.close" (config/session_schedule.yaml) resolved PER SESSION DATE, so an
    # exchange timing change moves the batch times with it; None = the fixed time above (tests, legacy HH:MM config).
    market_close_spec: str | None = None
    live_window_end_spec: str | None = None
    # T-930: a TRANSIENT failure is tried again by at most len() later passes, one attempt each, not before these
    # minutes after the previous failure; then the round stops until the next session (batch_scheduler.retry_policy).
    retry_backoff_minutes: tuple[float, ...] = (15.0, 60.0)

    def close_on(self, day: date) -> time:
        if self.market_close_spec is None and self.market_close is not None:
            return self.market_close
        return _resolve_on(self.market_close_spec or DEFAULT_CLOSE_SPEC, day, time(23, 59))

    def live_end_on(self, day: date) -> time:
        if self.live_window_end_spec is None and self.live_window_end is not None:
            return self.live_window_end
        return _resolve_on(self.live_window_end_spec or DEFAULT_LIVE_END_SPEC, day, time(23, 59))


def _resolve_on(spec: str | None, day: date, fixed: time) -> time:
    if not spec:
        return fixed
    resolved = market_schedule.resolve_time(spec, day)
    # No schedule row for that day: the latest time of the known eras' F&O close would be a guess; use end of day so
    # 'after close' jobs never run early and the Kite-heavy live window stays closed to them (fail closed).
    return resolved if resolved is not None else time(23, 59)


def _time_or_anchor(value, what: str) -> tuple[time, str | None]:
    """'HH:MM' -> (that time, None); a schedule anchor -> (today's resolution, the anchor)."""
    if market_schedule.is_anchor(value):
        today = datetime.now(IST).date()
        return _resolve_on(str(value).strip(), today, time(23, 59)), str(value).strip()
    return _hhmm(value, what), None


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
                        kite_heavy=bool(entry.get("kite_heavy", False)),
                        config_error_exit_codes=_exit_codes(entry.get("config_error_exit_codes"), name)))
    state = os.getenv("BATCH_SCHEDULER_STATE") or settings.get("state_file") or "orchestrator/data/batch_scheduler/state.json"
    market_close, market_close_spec = _time_or_anchor(settings.get("market_close_ist", DEFAULT_CLOSE_SPEC),
                                                      "market_close_ist")
    live_end, live_end_spec = _time_or_anchor(settings.get("live_window_end_ist", DEFAULT_LIVE_END_SPEC), "live_window_end_ist")
    return Settings(state_file=resolve(state),
                    calendar_file=resolve(settings.get("calendar_file") or "config/market_calendar.json"),
                    market_close=market_close, market_close_spec=market_close_spec,
                    live_window_end=live_end, live_window_end_spec=live_end_spec,
                    recovery_sessions=max(1, int(settings.get("recovery_sessions", 20))),
                    retry_delay_seconds=float(settings.get("retry_delay_seconds", 60)),
                    state_retention_days=int(settings.get("state_retention_days", 120)),
                    live_window_start=_hhmm(settings.get("live_window_start_ist", "09:15"), "live_window_start_ist"),
                    retry_backoff_minutes=_backoff(settings.get("retry_backoff_minutes", [15, 60])),
                    jobs=tuple(jobs))


def _exit_codes(value, name: str) -> tuple[int, ...]:
    try:
        codes = tuple(int(v) for v in (value or []))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name}: config_error_exit_codes must be a list of integers") from exc
    if any(c == 0 for c in codes):
        raise ConfigError(f"{name}: config_error_exit_codes cannot contain 0")
    return codes


def _backoff(value) -> tuple[float, ...]:
    try:
        minutes = tuple(float(v) for v in (value or []))
    except (TypeError, ValueError) as exc:
        raise ConfigError("retry_backoff_minutes must be a list of minutes") from exc
    if any(m <= 0 for m in minutes) or len(minutes) > 10:
        raise ConfigError("retry_backoff_minutes: 0-10 positive values")
    return minutes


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

    def answer(self, day: date) -> bool | None:
        """market_schedule's one trading-day answer (T-956): None when UNKNOWN."""
        return self.engine.trading_day(day)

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
