"""Timer-mode decisions for the F&O ban-list retry (T-216; the jobs scheduler's batches.yaml loop.ban_list_slots_ist).

NSE's static ban file answers this machine only intermittently, so the jobs scheduler retries it a few times a day
(07:30-08:55 morning, 17:30, 19:00, 21:30 IST) on top of the nightly batch. Each run first asks:
- is the target date a trading day? (exchange calendar, the same helper the batch scheduler uses; no guessed dates)
- is a list already stored for that date? (Orchestrator ban-list API; an empty "no bans" list counts as loaded)
and skips quietly when the answer says there is nothing to do. The list published in the evening is for the NEXT
trading day, so after `evening_cutoff_ist` the target is the next trading day, before it today.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from typing import Callable

import httpx

import market_schedule
from market_events.store import IST


def target_date(now: datetime, is_trading_day: Callable[[date], bool], cutoff: str = "16:00") -> date | None:
    """Trade date the ban list should cover at `now`, or None when no trading day is found within 10 days.
    G8 item 7: ``cutoff`` is 'HH:MM' or a schedule anchor (e.g. "CM_NONCAS.close+30m") resolved for today's era; an
    anchor with no era today is treated as 'after the cutoff' (look for the next trading day's list: fetch rather than
    miss one)."""
    local = now.astimezone(IST)
    day = local.date()
    resolved = market_schedule.resolve_time(cutoff, day)
    after = resolved is None or local.time().replace(tzinfo=None) >= resolved
    if after:
        day += timedelta(days=1)
    for _ in range(10):
        if is_trading_day(day):
            return day
        if not after:
            return None  # before the cutoff only today counts: a closed day needs no list
        day += timedelta(days=1)
    return None


def loaded_dates(url: str, transport: httpx.BaseTransport | None = None) -> set[str] | None:
    """Dates with a stored list per the Orchestrator ban-list API; None when it cannot be asked."""
    try:
        with httpx.Client(timeout=10, transport=transport) as client:
            response = client.get(url)
            response.raise_for_status()
            body = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    dates = {str(row.get("as_of_date")) for row in body.get("loads") or [] if isinstance(row, dict)}
    dates |= {str(row.get("as_of_date")) for row in body.get("entries") or [] if isinstance(row, dict)}
    return dates


def skip_reason(config: dict, *, now: datetime | None = None,
                is_trading_day: Callable[[date], bool] | None = None,
                transport: httpx.BaseTransport | None = None) -> str | None:
    """Why this timer run has nothing to do, or None to go ahead and fetch."""
    now = now or datetime.now(timezone.utc)
    cfg = (config.get("sources") or {}).get("nse_fo_ban") or {}
    if is_trading_day is None:
        try:
            from batch_scheduler.jobs import ExchangeCalendar, load_settings
            is_trading_day = ExchangeCalendar(load_settings().calendar_file).is_trading_day
        except Exception:  # calendar unreadable: fetch rather than miss a list
            return None
    target = target_date(now, is_trading_day, str(cfg.get("evening_cutoff_ist") or "16:00"))
    if target is None:
        return "not a trading day"
    push_url = os.getenv("MARKET_EVENTS_BAN_PUSH_URL", cfg.get("push_url") or "")
    if push_url:
        dates = loaded_dates(push_url, transport)
        if dates is not None and target.isoformat() in dates:
            return f"list for {target.isoformat()} already loaded"
    return None
