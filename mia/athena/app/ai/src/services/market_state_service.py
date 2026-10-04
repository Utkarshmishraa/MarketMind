"""
Market state service — single source of truth for "where should live data
come from right now?":

  market OPEN + Kite reachable   -> live quotes (REST/WebSocket/MCP)
  market CLOSED                  -> historical/offline data (last close)
  Kite NOT reachable (any time)  -> offline SSD store (data/tickers/, snapshot)

NSE/BSE equity market hours: 09:15-15:30 IST, Monday-Friday. Indian market
holidays are not modelled here (would require a holiday calendar feed) —
worth revisiting if false "market open" on a holiday becomes a problem.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

_IST = timezone(timedelta(hours=5, minutes=30))
_MARKET_OPEN_HOUR, _MARKET_OPEN_MIN = 9, 15
_MARKET_CLOSE_HOUR, _MARKET_CLOSE_MIN = 15, 30


def get_market_state(now: datetime | None = None) -> dict[str, Any]:
    """Return {"isOpen": bool, "session": str, "istTime": iso, "reason": str}."""
    ist_now = (now or datetime.now(timezone.utc)).astimezone(_IST)
    weekday = ist_now.weekday()  # 0=Mon .. 6=Sun
    minutes_now = ist_now.hour * 60 + ist_now.minute
    open_min = _MARKET_OPEN_HOUR * 60 + _MARKET_OPEN_MIN
    close_min = _MARKET_CLOSE_HOUR * 60 + _MARKET_CLOSE_MIN

    if weekday >= 5:
        return {"isOpen": False, "session": "closed_weekend", "istTime": ist_now.isoformat(), "reason": "weekend"}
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
