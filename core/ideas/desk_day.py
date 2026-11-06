"""GET /api/ideas/desk/day-policy: the desk's day facts for carried ideas, the session and the backtest strip (8 Oct 2026).

Overnight carry is allowed, so carried option ideas show the gap / weekend risk and the trading days left to expiry.
T-3092 (owner decision 6 Nov 2026, docs/DECISIONS.md): the new-idea sound policy (top-ranked only, none after the close)
and its ranked shortlist are deleted: every new idea notifies with sound.

Read-only. This module serves facts; nothing here approves, sends, orders, suppresses or changes a trading value.

* ``calendar``: config/market_calendar.json (NSE holidays, verified date and sources) for weekend / holiday and
  trading-days-to-expiry facts on carried ideas.
* ``session``: today's trading-day status and session from the session schedule helper (ideas/session.py).
* ``backtest_results`` (T-978): whether the night backtest results are current (ideas/backtest_freshness.py);
  the desk's status strip warns when they are older than the last session's night run.
* ``glossary`` (T-1359): the one plain-words glossary behind the Desk's '?' marks and the four card questions whose
  answers each card carries in ``plain`` (ideas/ideas/plain_glossary.py, static text).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter

import shared.session

from ideas.ideas.series import IST

log = logging.getLogger(__name__)
CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
CALENDAR_PATH = CONFIG_DIR / "market_calendar.json"


def load_calendar(path: Path | None = None) -> dict:
    """NSE holidays (YYYY-MM-DD) with the verification facts; ``available`` False with the reason when unreadable."""
    try:
        raw = json.loads((path or CALENDAR_PATH).read_text(encoding="utf-8"))
        holidays = sorted({str(d) for d in raw.get("holidays") or [] if re.match(r"^\d{4}-\d{2}-\d{2}$", str(d))})
        years = sorted({int(d[:4]) for d in holidays} | ({int(raw["year"])} if raw.get("year") else set()))
        return {"available": True, "reason": None, "holidays": holidays, "years": years,
                "verified_on": raw.get("verified_on"), "sources": list(raw.get("sources") or []),
                "special_sessions_pending_times": sorted(str(d) for d in raw.get("special_sessions_pending_times") or []),
                "exchange": raw.get("exchange"), "segment": raw.get("segment"),
                "source": "config/market_calendar.json"}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return {"available": False, "reason": f"market_calendar.json unreadable ({type(exc).__name__})",
                "holidays": [], "years": [], "verified_on": None, "sources": [], "source": "config/market_calendar.json"}


def is_trading_day(day: date, holidays: set[str]) -> bool:
    """May ``day`` be a session (T-956: shared.session's counting rule on the calendar's holidays)."""
    return shared.session.may_be_session(day, holidays)


def previous_trading_day(day: date, holidays: set[str]) -> date:
    return shared.session.previous_session(day, holidays)


def session_facts(now: datetime, engine_factory: Callable[[], Any] | None = None) -> dict:
    """Today's trading-day status and session from the session schedule helper; unknown when it cannot be read."""
    try:
        if engine_factory is None:
            from ideas.session import MarketSessionEngine
            engine_factory = MarketSessionEngine
        engine = engine_factory()
        today = now.astimezone(IST).date()
        # T-956: shared.session's answer; None = UNKNOWN (shown as unknown, never as open or closed)
        return {"trading_day": engine.trading_day(today), "session": str(engine.current_session(now)),
                "calendar_verified": bool(engine.calendar_verified(today)), "reason": None,
                "source": "ideas/session.py (config/session_schedule.yaml + market_calendar.json)"}
    except Exception as exc:  # noqa: BLE001 - unknown stays unknown
        return {"trading_day": None, "session": None, "calendar_verified": None,
                "reason": f"session schedule unreadable ({type(exc).__name__})", "source": "ideas/session.py"}


def backtest_results(now: datetime | None = None) -> dict:
    """T-978: night backtest freshness for the strip; any failure is UNAVAILABLE (never "current")."""
    try:
        from ideas import backtest_freshness
        return backtest_freshness.current_cached(now)
    except Exception as exc:  # noqa: BLE001
        return {"state": "UNAVAILABLE", "stale": True,
                "message": f"Backtest results freshness unknown ({type(exc).__name__}); treat them as not current."}


def build_policy(store, now: datetime | None = None, *, calendar_path: Path | None = None,
                 engine_factory: Callable[[], Any] | None = None) -> dict:
    now_given = now is not None
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    cal = load_calendar(calendar_path)
    return {"as_of": now.astimezone(IST).isoformat(), "today": today.isoformat(),
            "calendar": cal,
            "session": session_facts(now, engine_factory),
            "backtest_results": backtest_results(now if now_given else None),
            "glossary": _glossary(),   # T-1359: the Desk's one '?' glossary + the four card questions, served once
            "note": "Read-only facts for the desk. Nothing is sent outside the app."}


def _glossary() -> dict:
    """T-1359: ideas/ideas/plain_glossary.py (static text, no read)."""
    from ideas.ideas.plain_glossary import glossary
    return glossary()


def build_router(store) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/desk/day-policy")
    def day_policy():   # sync def: Starlette threadpool (SQLite + file reads), not the event loop
        return build_policy(store)

    return router
