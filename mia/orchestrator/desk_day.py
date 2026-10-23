"""GET /api/orchestrator/desk/day-policy: the desk's day facts for sound, the 15:45 summary and carried ideas (8 Oct 2026).

User decisions 8 Oct 2026 (docs/reviews/2026-10/market-expert-panel-2026-10-08.md Q4; DECISION-LEDGER NOTE 8 Oct):
F&O count limits stay off; the new-idea SOUND plays only for top-ranked ideas and never after 14:45 IST (exit and stop
sounds always play); a read-only daily summary from 15:45 IST; overnight carry is allowed, so carried option ideas show
the gap / weekend risk and the trading days left to expiry.

Read-only. This module serves facts; the desk (alerts-fx.js, desk-model.js) applies them. Nothing here approves, sends,
orders, suppresses or changes a trading value, and no alert is dropped: a silent new idea is still listed.

* ``new_idea_sound``: config/alerts.yaml ``new_idea_sound`` (top_ranked | all | off) and ``new_idea_sound_until``
  (HH:MM IST). An invalid value makes the policy UNAVAILABLE with the reason; the desk then keeps the earlier behaviour
  (every new idea may chime), so a config error never silences anything.
* ``ranking``: the day's ranked shortlist the system already has: the latest daily scan (orchestrator/ideas/scan.py,
  ranked by score per side) cut to config/ideas.yaml ``ranking.top_n``. An idea is top-ranked when its underlying and
  direction (CE / long = BUY list, PE / short = SELL list) are in that shortlist. The scan is current when its ``as_of``
  is the last completed session before today (or today after the close); otherwise the rank is UNAVAILABLE.
* ``calendar``: config/market_calendar.json (NSE holidays, verified date and sources) for weekend / holiday and
  trading-days-to-expiry facts on carried ideas.
* ``session``: today's trading-day status and session from the session schedule helper (orchestrator/session.py).
* ``backtest_results`` (T-978): whether the night backtest results are current (orchestrator/backtest_freshness.py);
  the desk's status strip warns when they are older than the last session's night run.
* ``glossary`` (T-1359): the one plain-words glossary behind the Desk's '?' marks and the four card questions whose
  answers each card carries in ``plain`` (orchestrator/ideas/plain_glossary.py, static text).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import yaml
from fastapi import APIRouter

import market_schedule
from config_cache import load_yaml

from orchestrator.ideas.series import IST

log = logging.getLogger(__name__)
CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
ALERTS_PATH = CONFIG_DIR / "alerts.yaml"
IDEAS_PATH = CONFIG_DIR / "ideas.yaml"
CALENDAR_PATH = CONFIG_DIR / "market_calendar.json"
INSTRUMENTS_PATH = CONFIG_DIR / "instruments.yaml"
SOUND_MODES = ("top_ranked", "all", "off")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DECISION = "user decision 8 Oct 2026 (market expert panel Q4; DECISION-LEDGER NOTE 8 Oct)"


def _yaml(path: Path) -> dict:
    data = load_yaml(path) or {}   # T-1515: parsed once per file content
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} is not a mapping")
    return data


def sound_policy(alerts_path: Path | None = None) -> dict:
    """The new-idea sound policy from alerts.yaml; ``valid`` False with the reason when a value is missing or invalid."""
    source = "config/alerts.yaml new_idea_sound, new_idea_sound_until, daily_summary_from"
    out = {"mode": None, "until_ist": None, "summary_from_ist": None, "valid": False, "reason": None,
           "source": source, "decided_by": DECISION,
           "exits_always_sound": True}
    try:
        raw = _yaml(alerts_path or ALERTS_PATH)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        out["reason"] = f"alerts.yaml unreadable ({type(exc).__name__})"
        return out
    mode, until, summary = raw.get("new_idea_sound"), raw.get("new_idea_sound_until"), raw.get("daily_summary_from")
    if isinstance(until, str) and not HHMM.match(until):   # T-874: a session-schedule anchor ('INDEX.close') -> today's HH:MM
        try:
            import market_schedule
            from datetime import datetime as _dt
            from orchestrator.ideas.series import IST as _IST
            resolved = market_schedule.resolve_time(until, _dt.now(_IST).date())
            until = resolved.strftime("%H:%M") if resolved else until
        except Exception:  # noqa: BLE001 - left as given: reported invalid below
            pass
    problems = []
    if mode not in SOUND_MODES:
        problems.append(f"new_idea_sound must be one of {', '.join(SOUND_MODES)} (got {mode!r})")
    if not (isinstance(until, str) and HHMM.match(until)):
        problems.append(f"new_idea_sound_until must be HH:MM IST (got {until!r})")
    if not (isinstance(summary, str) and HHMM.match(summary)):
        problems.append(f"daily_summary_from must be HH:MM IST (got {summary!r})")
    out.update(mode=mode if mode in SOUND_MODES else None,
               until_ist=until if isinstance(until, str) and HHMM.match(until) else None,
               summary_from_ist=summary if isinstance(summary, str) and HHMM.match(summary) else None)
    if problems:
        out["reason"] = "; ".join(problems)
    else:
        out["valid"] = True
    return out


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
    """May ``day`` be a session (T-956: market_schedule's counting rule on the calendar's holidays)."""
    return market_schedule.may_be_session(day, holidays)


def previous_trading_day(day: date, holidays: set[str]) -> date:
    d = day - timedelta(days=1)
    for _ in range(15):
        if is_trading_day(d, holidays):
            return d
        d -= timedelta(days=1)
    return d


def index_underlyings(path: Path | None = None) -> dict:
    """User decision 8 Oct 2026: an index idea always counts as top-ranked. The index list is config/instruments.yaml
    (segment INDEX: underlying and option_root, enabled or not); never a list of our own. Unreadable: empty + reason."""
    try:
        raw = _yaml(path or INSTRUMENTS_PATH)
        names = set()
        for row in raw.get("instruments") or []:
            if isinstance(row, dict) and str(row.get("segment") or "").upper() == "INDEX":
                names |= {str(row[k]).upper() for k in ("underlying", "option_root", "instrument_id") if row.get(k)}
        return {"symbols": sorted(names), "reason": None, "source": "config/instruments.yaml segment INDEX"}
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return {"symbols": [], "reason": f"instruments.yaml unreadable ({type(exc).__name__})",
                "source": "config/instruments.yaml segment INDEX"}


def shortlist(scan: dict | None, top_n: Any, today: date, holidays: set[str]) -> dict:
    """The day's ranked shortlist (scan rows already sorted by score per side, cut to top_n)."""
    base = {"available": False, "reason": None, "top_n": None, "scan_id": None, "scan_as_of": None,
            "expected_as_of": previous_trading_day(today, holidays).isoformat(), "buy": [], "sell": [],
            "source": "latest daily scan (ranked by score per side) cut to config/ideas.yaml ranking.top_n",
            "basis": "an index idea is always top-ranked (user decision 8 Oct 2026); a stock idea is top-ranked when its "
                     "underlying and direction are in this shortlist"}
    if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n < 1:
        return {**base, "reason": f"ideas.yaml ranking.top_n is not a positive whole number ({top_n!r})"}
    base["top_n"] = top_n
    if not scan:
        return {**base, "reason": "no daily scan stored yet"}
    as_of = str(scan.get("as_of") or "")
    base.update(scan_id=scan.get("scan_id"), scan_as_of=as_of or None)
    if as_of not in (base["expected_as_of"], today.isoformat()):
        return {**base, "reason": f"the latest daily scan is for {as_of or 'an unknown session'}, not for today's "
                                  f"shortlist (expected {base['expected_as_of']})"}

    def rows(side: str) -> list[dict]:
        listed = [r for r in scan.get(side) or [] if isinstance(r, dict) and r.get("symbol")]
        ranked = sorted(listed, key=lambda r: (r.get("rank") if isinstance(r.get("rank"), int) else 10 ** 6))
        return [{"symbol": str(r["symbol"]), "rank": r.get("rank") if isinstance(r.get("rank"), int) else i + 1,
                 "score": r.get("score")} for i, r in enumerate(ranked[:top_n])]

    return {**base, "available": True, "buy": rows("buy"), "sell": rows("sell")}


def session_facts(now: datetime, engine_factory: Callable[[], Any] | None = None) -> dict:
    """Today's trading-day status and session from the session schedule helper; unknown when it cannot be read."""
    try:
        if engine_factory is None:
            from orchestrator.session import MarketSessionEngine
            engine_factory = MarketSessionEngine
        engine = engine_factory()
        today = now.astimezone(IST).date()
        # T-956: market_schedule's answer; None = UNKNOWN (shown as unknown, never as open or closed)
        return {"trading_day": engine.trading_day(today), "session": str(engine.current_session(now)),
                "calendar_verified": bool(engine.calendar_verified(today)), "reason": None,
                "source": "orchestrator/session.py (config/session_schedule.yaml + market_calendar.json)"}
    except Exception as exc:  # noqa: BLE001 - unknown stays unknown
        return {"trading_day": None, "session": None, "calendar_verified": None,
                "reason": f"session schedule unreadable ({type(exc).__name__})", "source": "orchestrator/session.py"}


def backtest_results(now: datetime | None = None) -> dict:
    """T-978: night backtest freshness for the strip; any failure is UNAVAILABLE (never "current")."""
    try:
        from orchestrator import backtest_freshness
        return backtest_freshness.current_cached(now)
    except Exception as exc:  # noqa: BLE001
        return {"state": "UNAVAILABLE", "stale": True,
                "message": f"Backtest results freshness unknown ({type(exc).__name__}); treat them as not current."}


def build_policy(store, now: datetime | None = None, *, alerts_path: Path | None = None,
                 ideas_path: Path | None = None, calendar_path: Path | None = None, instruments_path: Path | None = None,
                 engine_factory: Callable[[], Any] | None = None) -> dict:
    now_given = now is not None
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    cal = load_calendar(calendar_path)
    # T-956: holidays plus pending special sessions (not trading days until their timings are verified)
    holidays = set(cal["holidays"]) | set(cal.get("special_sessions_pending_times") or [])
    try:
        top_n = ((_yaml(ideas_path or IDEAS_PATH).get("ranking") or {}).get("top_n"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        top_n = None
        log.warning("desk_day_ideas_config_unreadable error=%s", type(exc).__name__)
    try:
        scan = store.latest_scan() if store is not None else None
        ranking = shortlist(scan, top_n, today, holidays)
    except Exception as exc:  # noqa: BLE001 - unknown rank: stated, never guessed
        ranking = {**shortlist(None, top_n, today, holidays), "reason": f"daily scan unreadable ({type(exc).__name__})"}
    idx = index_underlyings(instruments_path)
    ranking["index_underlyings"] = idx["symbols"]          # always top-ranked, also when the scan is missing
    ranking["index_source"], ranking["index_reason"] = idx["source"], idx["reason"]
    return {"as_of": now.astimezone(IST).isoformat(), "today": today.isoformat(),
            "new_idea_sound": sound_policy(alerts_path), "ranking": ranking, "calendar": cal,
            "session": session_facts(now, engine_factory),
            "backtest_results": backtest_results(now if now_given else None),
            "glossary": _glossary(),   # T-1359: the Desk's one '?' glossary + the four card questions, served once
            "note":"Read-only facts for the desk. A silent new idea is still listed; exit and stop sounds always play. "
                    "Nothing is sent outside the app."}


def _glossary() -> dict:
    """T-1359: orchestrator/ideas/plain_glossary.py (static text, no read)."""
    from orchestrator.ideas.plain_glossary import glossary
    return glossary()


def build_router(store) -> APIRouter:
    router = APIRouter()

    @router.get("/api/orchestrator/desk/day-policy")
    def day_policy():   # sync def: Starlette threadpool (SQLite + file reads), not the event loop
        return build_policy(store)

    return router
