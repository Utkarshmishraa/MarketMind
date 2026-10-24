"""
Market state service — single source of truth for "where should live data
come from right now?":

  market OPEN + Kite reachable   -> live quotes (REST/WebSocket/MCP)
  market CLOSED                  -> historical/offline data (last close)
  Kite NOT reachable (any time)  -> offline SSD store (data/tickers/, snapshot)

Session hours come from the shared, effective-dated schedule mia/config/session_schedule.yaml through
mia/market_schedule.py (T-360), loaded BY PATH: The server's PYTHONPATH does not contain the mia root and the server must not
import another service's package; market_schedule.py is standard-library only. "Open" = F&O continuous trading
(09:15-15:40 since 3 Aug 2026, 09:15-15:30 before) on a trading day of the shared holiday calendar. A day the schedule
cannot verify is reported closed with session "unverified" (fail closed; was weekday-only, E-016/RV-011).
"""
from __future__ import annotations

import importlib.util
import os
import sys
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any

_IST = timezone(timedelta(hours=5, minutes=30))
_MIA_ROOT = Path(__file__).resolve().parents[3]


def _schedule_module():
    """mia/market_schedule.py loaded from its file (the same reader every service uses; no package import)."""
    mod = sys.modules.get("market_schedule")
    if mod is None:
        spec = importlib.util.spec_from_file_location("market_schedule", _MIA_ROOT / "market_schedule.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["market_schedule"] = mod
        spec.loader.exec_module(mod)
    return mod


def _schedule():
    env = os.environ.get("MARKET_CALENDAR_FILE")
    return _schedule_module().load(calendar_path=Path(env) if env else None)


def _fo_window(day: date) -> tuple[int, int] | None:
    """(open, close) of F&O continuous trading in minutes after midnight IST from the schedule; None = no row."""
    w = _schedule().window(day, "FO")
    return (w[0].hour * 60 + w[0].minute, w[1].hour * 60 + w[1].minute) if w else None


def fo_close_minutes(day: date) -> int | None:
    """F&O close of ``day`` in minutes after midnight IST (last moment a fill can occur); None = no schedule row."""
    w = _fo_window(day)
    return w[1] if w else None


def is_trading_day(day: date) -> bool | None:
    """market_schedule's one trading-day answer (T-956, the same function every MIA service uses): True on an open
    day, False on a weekend / holiday / pending special session, None when UNKNOWN (no verified calendar year)."""
    return _schedule().is_trading_day(day)


def scan_phase(now: datetime | None = None) -> str:
    """'session' (trading day, F&O session of the schedule), 'post_close' (trading day after it) or 'idle'."""
    ist_now = (now or datetime.now(timezone.utc)).astimezone(_IST)
    window = _fo_window(ist_now.date())
    if is_trading_day(ist_now.date()) is not True or window is None:   # UNKNOWN: idle (fail closed)
        return "idle"
    minutes = ist_now.hour * 60 + ist_now.minute
    if minutes < window[0]:
        return "idle"
    return "session" if minutes <= window[1] else "post_close"


def last_close_while_closed(now: datetime | None = None, lookback_days: int = 10) -> datetime | None:
    """T-1675: when no session is open at ``now``, the end (UTC) of F&O continuous trading of the last trading day at
    or before ``now``: candles stamped before it are final. Before today's open that is the previous session's close.
    None while a session is open, or when the calendar cannot say (UNKNOWN day or no session row): the caller then
    treats data as possibly still forming."""
    ist_now = (now or datetime.now(timezone.utc)).astimezone(_IST)
    for back in range(lookback_days + 1):
        day = ist_now.date() - timedelta(days=back)
        trading = is_trading_day(day)
        if trading is None:
            return None
        if not trading:
            continue
        window = _fo_window(day)
        if window is None:
            return None
        close = datetime.combine(day, dtime(window[1] // 60, window[1] % 60), _IST)
        if close > ist_now:
            if back == 0 and ist_now < datetime.combine(day, dtime(window[0] // 60, window[0] % 60), _IST):
                continue   # before today's open: the previous session's close is the answer
            return None    # today's session is open
        return close.astimezone(timezone.utc)
    return None


def get_market_state(now: datetime | None = None) -> dict[str, Any]:
    """Return {"isOpen": bool, "session": str, "istTime": iso, "reason": str}."""
    ist_now = (now or datetime.now(timezone.utc)).astimezone(_IST)
    minutes_now = ist_now.hour * 60 + ist_now.minute
    sched = _schedule()
    state = sched.day_state(ist_now.date())          # T-956: market_schedule's one answer, never a weekday rule here
    window = _fo_window(ist_now.date())
    if state == "WEEKEND":
        return {"isOpen": False, "session": "closed_weekend", "istTime": ist_now.isoformat(), "reason": "weekend"}
    if state == "HOLIDAY":
        return {"isOpen": False, "session": "closed_holiday", "istTime": ist_now.isoformat(), "reason": "holiday"}
    if state == "SPECIAL_PENDING":
        return {"isOpen": False, "session": "closed_special_pending", "istTime": ist_now.isoformat(),
                "reason": "special session timings not verified yet: not a trading day until they are"}
    if window is None or state != "OPEN":
        return {"isOpen": False, "session": "unverified", "istTime": ist_now.isoformat(),
                "reason": "; ".join(sched.status(ist_now.date()).reasons) or "session schedule unavailable"}
    open_min, close_min = window
    if minutes_now < open_min:
        return {"isOpen": False, "session": "pre_market", "istTime": ist_now.isoformat(), "reason": "before_open"}
    if minutes_now > close_min:
        return {"isOpen": False, "session": "post_market", "istTime": ist_now.isoformat(), "reason": "after_close"}
    return {"isOpen": True, "session": "open", "istTime": ist_now.isoformat(), "reason": "within_trading_hours"}


def kite_credentials_available() -> bool:
    """True if Kite API key + access token are configured (not whether the token is still valid)."""
    from src.services.kite_auth_service import _read_env
    api_key = _read_env("ZERODHA_API_KEY")
    access_token = _read_env("ZERODHA_ACCESS_TOKEN")
    return bool(api_key and access_token)


def resolve_data_mode() -> dict[str, Any]:
    """
    Decide the data mode the rest of the app should use right now.
    Returns {"mode": "live"|"historical"|"offline", **market_state, "kiteConfigured": bool}.
    """
    state = get_market_state()
    has_kite = kite_credentials_available()
    if not has_kite:
        mode = "offline"
    elif not state["isOpen"]:
        mode = "historical"
    else:
        mode = "live"
    return {"mode": mode, "kiteConfigured": has_kite, **state}


def demo_data_allowed(now: datetime | None = None) -> tuple[bool, str]:
    """8 Oct 2026 (live-demo rule): fixed example / demo values may be served only OUTSIDE market hours (weekend,
    holiday, before the open, after the F&O close). An open or unverified session refuses them (fails closed)."""
    state = get_market_state(now)
    # 9 Oct 2026 (live): the exchange pre-open (09:00-09:15 IST) is part of the session for this rule, as the
    # Orchestrator's TEST-mode switch already treats it; demo values were served at 09:07 on the demo day.
    pre_open = False
    if state["session"] == "pre_market":
        try:
            t = datetime.fromisoformat(state["istTime"]).time()
            pre_open = t >= dtime(9, 0)
        except (TypeError, ValueError):
            pre_open = True   # unreadable clock: fail closed
    if state["isOpen"] or state["session"] == "unverified" or pre_open:
        return False, (f"No live data: demo / example values are off during market hours "
                       f"(session {state['session']}: {state['reason']}).")
    return True, f"outside market hours ({state['session']})"
