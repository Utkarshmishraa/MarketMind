"""T-283 (04-ui-ux 4.3): the page mode from the exchange calendar (MarketSessionEngine), never the browser clock.
PRE_OPEN | LIVE | CLOSING | CLOSED | HOLIDAY, or UNKNOWN when the calendar cannot say (shown as unknown, never guessed).
Display only; changes no gate, alert or trade rule. PRE_OPEN starts at SESSION_PRE_OPEN_FROM (IST, default 08:00)."""
from __future__ import annotations

import os
from datetime import datetime, time, timezone

from orchestrator.session import IST, MarketSession, MarketSessionEngine

_LIVE = {MarketSession.OPENING, MarketSession.ACTIVE, MarketSession.LATE_SESSION}


def _pre_open_from() -> time:
    try:
        h, m = os.getenv("SESSION_PRE_OPEN_FROM", "08:00").split(":")
        return time(int(h), int(m))
    except ValueError:
        return time(8, 0)


def mode(engine: MarketSessionEngine | None = None, now: datetime | None = None) -> dict:
    engine = engine or MarketSessionEngine()
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    session = engine.current_session(now)
    trading_day = engine.is_market_open_today(now.date())
    if session is MarketSession.UNKNOWN:
        m, label = "UNKNOWN", "Exchange calendar not verified for today"
    elif session is MarketSession.HOLIDAY:
        m, label = "HOLIDAY", "Exchange holiday"
    elif session in _LIVE:
        m, label = "LIVE", "In session"
    elif session is MarketSession.CLOSING:
        m, label = "CLOSING", "Closing window"
    elif session is MarketSession.CLOSING_AUCTION:
        m, label = "CLOSING", "Closing auction: index frozen, derivatives still trading"
    elif trading_day and now < engine.session_open_time(now.date()) and (session is MarketSession.PRE_MARKET or now.time() >= _pre_open_from()):
        m, label = "PRE_OPEN", "Pre-open"
    else:
        m, label = "CLOSED", "Closed"
    out = {"mode": m, "label": label, "session": session.value, "trading_day": trading_day,
           "calendar_verified": engine.calendar_verified(now.date()), "as_of": now.isoformat(), "source": "exchange calendar",
           "opens_in_seconds": None, "closes_in_seconds": None}
    if m == "PRE_OPEN":
        out["opens_in_seconds"] = max(0, int((engine.session_open_time(now.date()) - now.astimezone(timezone.utc)).total_seconds()))
    elif session is MarketSession.CLOSING_AUCTION:
        out["closes_in_seconds"] = max(0, int((engine.derivatives_close_time(now.date()) - now.astimezone(timezone.utc)).total_seconds()))
    elif m in ("LIVE", "CLOSING"):
        out["closes_in_seconds"] = max(0, int((engine.session_close_time(now.date()) - now.astimezone(timezone.utc)).total_seconds()))
    if hasattr(engine, "schedule_status"):
        out["schedule"] = engine.schedule_status(now)     # T-360: era, sources, UNVERIFIED reasons
    return out
