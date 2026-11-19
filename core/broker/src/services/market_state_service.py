"""
Market state service — single source of truth for "where should live data
come from right now?":

  market OPEN + Kite reachable   -> live quotes (REST/WebSocket/MCP)
  market CLOSED                  -> historical/offline data (last close)
  Kite NOT reachable (any time)  -> offline SSD store (data/tickers/, snapshot)

Session hours come from the shared, effective-dated schedule core/config/session_schedule.yaml through
core/shared/session.py (T-360), loaded BY PATH: The server's PYTHONPATH does not contain the mia root and the server must not
import another service's package; shared/session.py is standard-library only. "Open" = F&O continuous trading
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
    """core/shared/session.py loaded from its file (the same reader every service uses; no package import)."""
    mod = sys.modules.get("_mia_shared_session")
    if mod is None:
        spec = importlib.util.spec_from_file_location("_mia_shared_session", _MIA_ROOT / "shared/session.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["_mia_shared_session"] = mod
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
    """shared.session's one trading-day answer (T-956, the same function every core service uses): True on an open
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


def bars_final_at(now: datetime | None = None, *, day_bars: bool = False) -> datetime | None:
    """shared.session.bars_final_at (the one quiet-market rule, shared with market_data) on the server's calendar:
    when candles read off-market became final, or None while prices can move / the calendar cannot say."""
    return _schedule_module().bars_final_at(now or datetime.now(timezone.utc), _schedule(), day_bars=day_bars)


def settled_since(now: datetime | None = None, *, day_bars: bool = False) -> datetime | None:
    """shared.session.settled_since (THE "bars are final now" answer) on the server's calendar: the instant the quiet
    spell's bars became final once it has passed, else None (prices can move, bars still settling, calendar unsure)."""
    return _schedule_module().settled_since(now or datetime.now(timezone.utc), _schedule(), day_bars=day_bars)


def day_close_provisional(session: date, read_at: datetime) -> bool:
    """shared.session.day_close_provisional (T-3186): a candle of ``session`` read at ``read_at`` may still hold the
    pre-auction close (Kite's candle is final from the next morning, day_close_settled_at)."""
    return _schedule_module().day_close_provisional(session, read_at)


def ist_now(now: datetime | None = None) -> datetime:
    """``now`` (default: the wall clock) in IST. Containers run on UTC, so a bare ``date.today()`` is the previous IST
    day between 00:00 and 05:30 IST; every server date that means "the market's day" comes from here."""
    return (now or datetime.now(timezone.utc)).astimezone(_IST)


def ist_today(now: datetime | None = None) -> date:
    return ist_now(now).date()


def quiet_since(now: datetime | None = None) -> datetime | None:
    """shared.session.quiet_since on the server's calendar: the F&O close that began the current quiet spell (no price
    can move between it and ``now``), or None while prices can move / the calendar cannot say."""
    return _schedule_module().quiet_since(now or datetime.now(timezone.utc), _schedule())


def session_of(now: datetime | None = None) -> date | None:
    """shared.session.session_of on the server's calendar: the trading session an instant belongs to (a weekend, a
    holiday or a morning before the pre-open belongs to the last session); None when the calendar cannot say."""
    return _schedule_module().session_of(now or datetime.now(timezone.utc), _schedule())


def settlement_day(trade_day: date) -> date:
    """T-2389: the day equity cash trades of ``trade_day`` settle: T+1 rolling settlement, one session after the
    trade (SEBI circular SEBI/HO/MRD2/DCAP/P/CIR/2021/628, 7 Sep 2021, "Introduction of T+1 rolling settlement on an
    optional basis", https://www.sebi.gov.in/legal/circulars/sep-2021/introduction-of-t-1-rolling-settlement-on-an-optional-basis_52462.html;
    T+1 for all scrips from 27 Jan 2023, SEBI consultation paper on settlement and risk management, Aug 2026,
    https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1786016613321.pdf; both retrieved 2026-10-30). The next
    session of shared.session's calendar; a settlement holiday that is a trading day is not in the calendar, so the
    date is the expected one (display only: no decision reads it)."""
    return _schedule_module().next_session(trade_day, schedule=_schedule())


def previous_session(day: date, *, inclusive: bool = False) -> date:
    """shared.session.previous_session on the server's calendar (weekends, holidays skipped; Muhurat counts)."""
    return _schedule_module().previous_session(day, schedule=_schedule(), inclusive=inclusive)


def count_sessions(start: date, end: date) -> int:
    """Sessions in [start, end] by shared.session's session-COUNT rule (``may_be_session``: weekends and verified
    holidays skipped, Muhurat counted, an unverified weekday counted). Never an "is the market open" answer."""
    sched, count, day = _schedule(), 0, start
    while day <= end:
        count += bool(sched.may_be_session(day))
        day += timedelta(days=1)
    return count


def session_open_at(day: date, segment: str = "CM_CAS") -> datetime | None:
    """IST datetime of ``segment``'s continuous open on ``day`` (Muhurat 8 Nov 2026: 14:20); None when no era."""
    return _schedule_module().session_open_at(day, segment, _schedule())


def session_close_at(day: date, segment: str = "CM_CAS") -> datetime | None:
    """IST datetime where ``segment``'s CONTINUOUS trading ends on ``day`` (shared.session ``close_time``: CM_CAS 15:15 in
    the closing-auction era); None when ``day`` is not a verified trading day or no era covers it."""
    return _schedule().at(day, _schedule().close_time(day, segment))


def day_bar_final_at(day: date) -> datetime | None:
    """When ``day``'s day candle became final: the end of its last trading phase plus the bar settle (the instant
    ``bars_final_at(..., day_bars=True)`` gives for that day). None when no schedule era covers the day."""
    mod, sched = _schedule_module(), _schedule()
    end = sched.day_bar_end(day)
    return sched.at(day, end) + timedelta(seconds=mod.BAR_SETTLE_SECONDS) if end is not None else None


def resolve_time(value: str, day: date) -> dtime | None:
    """A schedule anchor such as 'FO.close' or 'CM_CAS.open-25m' resolved for ``day``; None when no era."""
    return _schedule_module().resolve_time(value, day, _schedule())


WATCHED_START = "CM_CAS.open-25m"   # the session recorder's window as the batch loop runs it (08:50; Muhurat 13:55)
WATCHED_STOP = "FO.close"           # ... to the F&O close of the day (15:40 in the CAS era; Muhurat 15:40)


def watched_window(now_ist: datetime) -> tuple:
    """(trading day? True/False/None, WATCHED_START, WATCHED_STOP) of ``now_ist``'s day from shared.session; the times
    are None off a trading day or when the day has no schedule row."""
    day = now_ist.date()
    trading = is_trading_day(day)
    if trading is not True:
        return trading, None, None
    return trading, resolve_time(WATCHED_START, day), resolve_time(WATCHED_STOP, day)


def watched(now_ist: datetime) -> bool:
    """True while the server's answers are watched: WATCHED_START to WATCHED_STOP of a trading day (shared.session
    anchors, so a special session has its own times). An unverified day or a day with no schedule row counts as
    watched (fail closed: the freshness rules apply)."""
    trading, start, stop = watched_window(now_ist)
    if trading is False:
        return False
    if start is None or stop is None:
        return True
    return start <= now_ist.time().replace(tzinfo=None) < stop


def stale_limit(seconds: float):
    """T-2298 / T-2598: a stale-while-revalidate window (src/core/swr.py) that follows the market schedule: ``seconds``
    while the answers are watched, no age limit outside (nobody reads often then, so every read after a quiet spell
    would wait for the slow source; the last value is served at once, labelled with its own time, while one background
    read replaces it)."""
    import math

    return lambda: seconds if watched(ist_now()) else math.inf


def get_market_state(now: datetime | None = None) -> dict[str, Any]:
    """Return {"isOpen": bool, "session": str, "istTime": iso, "reason": str}."""
    ist_now = (now or datetime.now(timezone.utc)).astimezone(_IST)
    minutes_now = ist_now.hour * 60 + ist_now.minute
    sched = _schedule()
    state = sched.day_state(ist_now.date())          # T-956: shared.session's one answer, never a weekday rule here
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
    """True if a Kite API key + access token are configured for any registered account (T-3391: the app runs on
    whichever key is logged in); not whether the token is still valid."""
    from src.services.kite_auth_service import any_account_logged_in
    return any_account_logged_in()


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
    # The pre-open start comes from the schedule (CM pre-open; Muhurat 8 Nov 2026: 14:05); no row: fail closed.
    pre_open = False
    if state["session"] == "pre_market":
        try:
            at = datetime.fromisoformat(state["istTime"])
            window = _schedule().window(at.date(), "CM_CAS", "preopen")
            pre_open = window is None or at.time().replace(tzinfo=None) >= window[0]
        except (TypeError, ValueError):
            pre_open = True   # unreadable clock: fail closed
    if state["isOpen"] or state["session"] == "unverified" or pre_open:
        return False, (f"No live data: demo / example values are off during market hours "
                       f"(session {state['session']}: {state['reason']}).")
    return True, f"outside market hours ({state['session']})"
