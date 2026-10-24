"""THE Kite history blackout rule (G8 #5, time-awareness audit): one function for the backtest fetch, the replay run,
the batch night hold and the user-strategy night job.

Inside ``config/backtest.yaml`` fetch.blackout_ist on any day that is or may be a session: market_schedule's
trading-day answer True, or None = UNKNOWN (fail closed). A verified weekend / holiday has no blackout; a served special
session (Muhurat Sunday) has one around its own times. Bounds are 'HH:MM' or schedule anchors resolved in the day's era
(default 'CM_CAS.open-30m' to 'FO.close+5m' = 08:45-15:45 on a regular day). No weekday list, no clock of its own.

Depends on market_schedule and config_cache only (no orchestrator import), so research code may use it.
"""
from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path
from typing import Callable

import market_schedule
from market_schedule import IST

BACKTEST_CONFIG = Path(__file__).resolve().parents[1] / "config" / "backtest.yaml"


def window(day: date, start_spec, end_spec) -> tuple[time, time] | None:
    """[start, end) of the blackout on ``day``; None when an anchor has no era that day (the whole day is held)."""
    start, end = market_schedule.resolve_time(start_spec, day), market_schedule.resolve_time(end_spec, day)
    return (start, end) if start is not None and end is not None else None


def active(now: datetime, start_spec, end_spec,
           is_trading_day: Callable[[date], bool | None] | None = None) -> bool:
    local = now.astimezone(IST)
    day = local.date()
    answer = (is_trading_day or market_schedule.load().is_trading_day)(day)
    if answer is False:
        return False
    bounds = window(day, start_spec, end_spec)
    return bounds is None or bounds[0] <= local.time().replace(tzinfo=None) < bounds[1]


def configured(path: Path | str | None = None) -> dict:
    """fetch.blackout_ist of config/backtest.yaml ({} when not set); an unreadable file raises (never a guess)."""
    from config_cache import load_yaml
    return dict(((load_yaml(path or BACKTEST_CONFIG) or {}).get("fetch") or {}).get("blackout_ist") or {})


def active_now(now: datetime, path: Path | str | None = None) -> bool:
    """The configured blackout at ``now`` (backtest.yaml); no configured window = no blackout."""
    bounds = configured(path)
    return bool(bounds) and active(now, bounds["start"], bounds["end"])
