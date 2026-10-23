"""T-495 event annotation for an entry card: results, RBI policy and Union Budget days inside the card's window.

INFORMATION ONLY (R-100, user 6 Oct 2026: "event days are NOT blocked: every idea is annotated with the event flag
only"; D-006). Nothing here gates, approves, sizes or blocks a card. The output is the EVENT_IN_WINDOW flag and one
checklist item for the card.

Honest unknowns: an event source that is missing, unreadable, stale or does not cover the symbol is reported as
"event data unavailable: <reason>". It is never turned into "no event". The answer is one of
- EVENT_IN_WINDOW   at least one known event falls in the window (other sources may still be unavailable; listed),
- UNAVAILABLE       no event found, but at least one required source could not be read or is stale,
- NO_EVENT_FOUND    every required source was read, fresh, covers the symbol and the window, and has no event.

Sources (all read-only, local files; nothing here downloads or calls a broker):
- `market_events` store (config/market_events.yaml `data_dir`, written by the nightly `market_events.cli download`
  batch, config/batches.yaml): `nse_board_meetings` + `nse_event_calendar` for RESULTS of the card's own symbol,
  `rbi_mpc` for the RBI policy decision day (RBI press release prid=62422, reviewed schedule).
- config/event_calendar.yaml (T-483): dated RBI_POLICY / BUDGET / RESULTS / OTHER entries with a primary source.

Freshness: the batch runs after the close of each trading session (16:00 IST). A NSE source is fresh when its last
successful download is at or after the close (15:30 IST) of the previous trading session, so during a session the
previous evening's download is required. The RBI schedule is reviewed data: it covers the window only up to its last
listed meeting.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterable

import yaml

from config_cache import load_yaml

import market_schedule

log = logging.getLogger(__name__)

STATE_EVENT, STATE_UNAVAILABLE, STATE_NONE = "EVENT_IN_WINDOW", "UNAVAILABLE", "NO_EVENT_FOUND"
FLAG = "EVENT_IN_WINDOW"
RESULTS_SOURCES = ("nse_board_meetings", "nse_event_calendar")
FORWARD_RESULTS_SOURCE = "nse_event_calendar"   # T-848: the only RESULTS source that covers the whole window
RBI_SOURCE = "rbi_mpc"
CALENDAR_KINDS = ("RBI_POLICY", "BUDGET", "RESULTS", "OTHER")
# Index underlyings: results are a single-company event, so they do not apply to the index itself.
# T-905 / SSOT-02: every alias form from the one index-name home (the old copy missed "NIFTY FIN SERVICE", "NIFTY BANK")
from market_contracts.kite_names import INDEX_ALIASES as INDEX_UNDERLYINGS  # noqa: E402
CHECKLIST_LABEL = "Results / RBI policy / Budget in the window"


def _ist():
    from zoneinfo import ZoneInfo
    return ZoneInfo("Asia/Kolkata")


def _aware(value: Any) -> datetime | None:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_ist())


def _is_trading_day(day: date, holidays: set[str]) -> bool:
    return market_schedule.may_be_session(day, holidays)   # T-1613: the one counting rule (special sessions count)


def add_trading_days(start: date, n: int, holidays: set[str]) -> date:
    day = start
    while n > 0:
        day += timedelta(days=1)
        if _is_trading_day(day, holidays):
            n -= 1
    return day


def fresh_since(now: datetime, holidays: set[str], schedule=None) -> datetime:
    """The close of the trading session before today (IST): a download at or after it is fresh."""
    day = now.astimezone(_ist()).date() - timedelta(days=1)
    while not _is_trading_day(day, holidays):
        day -= timedelta(days=1)
    # T-492: the cash-market close of that day from config/session_schedule.yaml (CM_NONCAS continuous close: 15:30
    # in both eras, NSE/CMTR/74466); 23:59 when no era covers the day (never fresher than the real close).
    close = (schedule or market_schedule.load()).close_time(day, "CM_NONCAS") or time(23, 59)
    return datetime.combine(day, close, _ist())


def window_for(*, now: datetime, horizon: str | None, kind: str | None, expiry: date | None,
               horizon_sessions: dict[str, int], holidays: set[str]) -> tuple[date, date, str]:
    """(from, to, basis). Options: up to the contract's expiry (an event before expiry moves its premium).
    FLASH / SHORT_TERM: today plus the horizon's `max_sessions` (config/ideas.yaml). Anything else: today only."""
    today = now.astimezone(_ist()).date()
    if str(kind or "").upper() == "OPTION" and expiry is not None and expiry >= today:
        return today, expiry, "today to the contract expiry"
    sessions = horizon_sessions.get(str(horizon or "").upper())
    if sessions:
        return today, add_trading_days(today, int(sessions), holidays), f"today plus {int(sessions)} sessions ({horizon})"
    return today, today, "today (intraday)"


# ── readers (each returns data plus a reason when unusable) ──────────────────
def read_calendar(path: Path) -> tuple[list[dict] | None, str | None]:
    """config/event_calendar.yaml entries; (None, reason) when the file is missing or unreadable."""
    try:
        data = load_yaml(path)   # T-1515: parsed once per file content
    except OSError as exc:
        return None, f"config/event_calendar.yaml not readable ({type(exc).__name__})"
    except yaml.YAMLError:
        return None, "config/event_calendar.yaml is not valid YAML"
    if not isinstance(data, dict) or not isinstance(data.get("events", []), list):
        return None, "config/event_calendar.yaml has no events list"
    out = []
    for item in data.get("events") or []:
        if not isinstance(item, dict):
            continue
        try:
            day = date.fromisoformat(str(item["date"]))
        except (KeyError, ValueError):
            continue
        kind = str(item.get("kind") or "OTHER").upper()
        symbols = item.get("symbols") or []
        out.append({"date": day, "kind": kind if kind in CALENDAR_KINDS else "OTHER", "label": str(item.get("label") or ""),
                    "symbols": [str(s).upper() for s in symbols] if isinstance(symbols, list) else [],
                    "source": str(item.get("source") or "")})
    return out, None


def _source_usable(name: str, payload: dict | None, *, since: datetime) -> str | None:
    """None when the store file was downloaded fresh; otherwise the reason it cannot be used."""
    if payload is None:
        return f"{name} has no stored download (file missing or unreadable)"
    success = _aware(payload.get("last_success_at"))
    if success is None:
        error = payload.get("error")
        return f"{name} never downloaded successfully" + (f" (last error: {error})" if error else "")
    if success < since:
        stamp = success.astimezone(_ist()).strftime("%d %b %H:%M IST")
        return f"{name} is stale (last good download {stamp}, needs one after {since.strftime('%d %b %H:%M IST')})"
    return None


# ── pure evaluation ──────────────────────────────────────────────────────────
def evaluate(symbol: str | None, start: date, end: date, *, now: datetime, sources: dict[str, dict | None],
             calendar: tuple[list[dict] | None, str | None], universe: set[str] | None,
             holidays: set[str], basis: str = "", schedule=None) -> dict:
    """The card's event annotation. Pure: every input is passed in (``schedule``: the session schedule, else loaded)."""
    sym = (symbol or "").upper().strip()
    index = sym in INDEX_UNDERLYINGS
    since = fresh_since(now, holidays, schedule)
    cal_events, cal_reason = calendar
    hits: dict[tuple, dict] = {}
    coverage: list[dict] = []

    def hit(kind: str, day: date, label: str, origin: str, url: str, event_symbol: str | None) -> None:
        key = (kind, day.isoformat(), event_symbol or "")
        if key in hits:
            if origin not in hits[key]["sources"]:
                hits[key]["sources"].append(origin)
            return
        hits[key] = {"kind": kind, "date": day.isoformat(), "label": label, "symbol": event_symbol,
                     "sources": [origin], "source_url": url}

    def stored(name: str) -> Iterable[dict]:
        for event in (sources.get(name) or {}).get("events") or []:
            try:
                day = date.fromisoformat(str(event.get("date"))[:10])
            except ValueError:
                continue
            known = _aware(event.get("known_at"))
            if known is not None and known > now:     # never an event before it was public / first seen
                continue
            yield day, event

    # RESULTS of the card's own symbol
    if not sym:
        coverage.append({"kind": "RESULTS", "state": STATE_UNAVAILABLE, "reason": "the card names no underlying"})
    elif index:
        coverage.append({"kind": "RESULTS", "state": "NOT_APPLICABLE",
                         "reason": f"{sym} is an index: constituent results are not tracked here"})
    else:
        problems, usable = [], []
        for name in RESULTS_SOURCES:
            payload = sources.get(name)
            why = _source_usable(name, payload, since=since)
            if why is None and ((payload or {}).get("meta") or {}).get("universe") == "FO":
                if universe is None:
                    why = f"{name} keeps F&O underlyings only and the Kite NFO catalogue is unreadable"
                elif sym not in universe:
                    why = f"{name} keeps F&O underlyings only; {sym} is not one"
            (problems if why else usable).append(why or name)
        for name in usable:
            for day, event in stored(name):
                if event.get("event_type") == "RESULTS" and str(event.get("symbol") or "").upper() == sym \
                        and start <= day <= end:
                    hit("RESULTS", day, str(event.get("title") or "Financial results"), name,
                        str(event.get("source_url") or ""), sym)
        # T-848: only the forward event calendar can say "no results in the window". The board-meetings API lists the
        # latest intimations only (20 rows on 17 Oct 2026, vs 410 forward rows in the event calendar), so a failed
        # calendar with fresh board meetings is UNAVAILABLE, never NO_EVENT_FOUND (a board-meetings hit still flags).
        if FORWARD_RESULTS_SOURCE not in usable and usable:
            problems.append(f"{', '.join(usable)} lists recent intimations only, not the forward calendar")
        coverage.append({"kind": "RESULTS", "state": "OK" if FORWARD_RESULTS_SOURCE in usable else STATE_UNAVAILABLE,
                         "sources": usable, "reason": "; ".join(problems) or None})

    # RBI policy decision day (market-wide): rbi_mpc store plus calendar RBI_POLICY entries
    rbi_days: list[date] = []
    rbi_payload = sources.get(RBI_SOURCE)
    for day, event in stored(RBI_SOURCE):
        if event.get("event_type") != "RBI_MPC_DECISION":
            continue
        rbi_days.append(day)
        if start <= day <= end:
            hit("RBI_POLICY", day, str(event.get("title") or "RBI MPC policy decision"), RBI_SOURCE,
                str(event.get("source_url") or ""), None)
    for event in cal_events or []:
        if event["kind"] == "RBI_POLICY":
            rbi_days.append(event["date"])
    if rbi_payload is None and cal_events is None:
        coverage.append({"kind": "RBI_POLICY", "state": STATE_UNAVAILABLE,
                         "reason": f"{RBI_SOURCE} has no stored download and {cal_reason}"})
    elif not rbi_days:
        coverage.append({"kind": "RBI_POLICY", "state": STATE_UNAVAILABLE, "reason": "no RBI MPC dates are stored"})
    elif end > max(rbi_days):
        coverage.append({"kind": "RBI_POLICY", "state": STATE_UNAVAILABLE,
                         "reason": f"RBI MPC schedule is known only through {max(rbi_days).isoformat()}"})
    else:
        coverage.append({"kind": "RBI_POLICY", "state": "OK", "through": max(rbi_days).isoformat()})

    # config/event_calendar.yaml: every kind, market-wide or for this symbol
    if cal_events is None:
        coverage.append({"kind": "BUDGET", "state": STATE_UNAVAILABLE, "reason": cal_reason})
    else:
        for event in cal_events:
            if not start <= event["date"] <= end or (event["symbols"] and sym not in event["symbols"]):
                continue
            hit(event["kind"], event["date"], event["label"], "config/event_calendar.yaml", event["source"],
                sym if event["symbols"] else None)
        budgets = [e["date"] for e in cal_events if e["kind"] == "BUDGET" and e["date"] >= start]
        coverage.append({"kind": "BUDGET", "state": "OK" if budgets else "NOT_LISTED",
                         "reason": None if budgets else "no Union Budget date in config/event_calendar.yaml yet "
                                                        "(add it from the Ministry of Finance / PIB notice)"})

    events = sorted(hits.values(), key=lambda e: (e["date"], e["kind"]))
    unavailable = [f"{c['kind']}: {c['reason']}" for c in coverage if c["state"] == STATE_UNAVAILABLE]
    notes = [f"{c['kind']}: {c['reason']}" for c in coverage if c["state"] in ("NOT_LISTED", "NOT_APPLICABLE")]
    if events:
        state = STATE_EVENT
        detail = "; ".join(f"{e['label']} on {e['date']}" for e in events)
        if unavailable:
            detail += " (also event data unavailable: " + "; ".join(unavailable) + ")"
    elif unavailable:
        state, detail = STATE_UNAVAILABLE, "event data unavailable: " + "; ".join(unavailable)
    else:
        state, detail = STATE_NONE, f"no results, RBI policy or Budget day from {start.isoformat()} to {end.isoformat()}"
    return {"information_only": True, "gate": False, "flag": FLAG if events else None, "state": state,
            "detail": detail, "window": {"from": start.isoformat(), "to": end.isoformat(), "basis": basis},
            "symbol": sym or None, "events": events, "coverage": coverage, "unavailable": unavailable, "notes": notes,
            "checklist_item": {"id": "event_window", "label": CHECKLIST_LABEL, "state": state, "detail": detail,
                               "blocks": False}}


# ── I/O wrapper used by the card facts ───────────────────────────────────────
def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def shared_inputs(*, events_dir: Path | None = None, calendar_path: Path | None = None,
                  catalogue_path: Path | None = None, horizon_sessions: dict[str, int] | None = None,
                  holidays: set[str] | None = None, schedule=None) -> dict:
    """The local files every card's event check reads (event store config and downloads, the event calendar, the Kite
    NFO universe, holidays, horizon sessions, the session schedule). T-927: a list annotation reads them once and
    passes the dict to every for_card(shared=...); for_card without it reads them itself. Raises on a read failure
    (the caller then lets each card read and report it, as before)."""
    from market_events import store as me_store
    from market_events.sources import load_universe
    from orchestrator import option_guide
    config = me_store.load_config()
    directory = Path(events_dir) if events_dir else me_store.data_dir(config)
    sources = {name: _read_json(directory / f"{name}.json") for name in (*RESULTS_SOURCES, RBI_SOURCE)}
    catalogue = catalogue_path or me_store.resolve(config.get("kite_catalogue_file") or "")
    holiday_set = option_guide.holidays() if holidays is None else holidays
    if horizon_sessions is None:
        # T-1597: the one source of the live time limit (ideas.yaml equity.flash / equity.short_term max_sessions); the
        # old top-level params.get("flash") read found nothing, so every Flash / Short Term window shrank to today only
        from orchestrator.ideas.lifecycle import time_limit_sessions
        from orchestrator.ideas.params import load_params
        params = load_params()
        horizon_sessions = {h: time_limit_sessions(h, params) for h in ("FLASH", "SHORT_TERM")}
    return {"sources": sources, "holidays": holiday_set, "horizon_sessions": horizon_sessions,
            "calendar": read_calendar(calendar_path or option_guide.CONFIG_DIR / "event_calendar.yaml"),
            "universe": load_universe(catalogue), "schedule": schedule}


def for_card(*, underlying: str | None, kind: str | None, expiry: date | None, horizon: str | None, now: datetime,
             events_dir: Path | None = None, calendar_path: Path | None = None,
             catalogue_path: Path | None = None, horizon_sessions: dict[str, int] | None = None,
             holidays: set[str] | None = None, shared: dict | None = None) -> dict:
    """Reads the local event files and evaluates the card. Never raises: a failure is reported as UNAVAILABLE.
    ``shared`` (shared_inputs()): the files already read once for the whole list."""
    try:
        got = shared if shared is not None else shared_inputs(
            events_dir=events_dir, calendar_path=calendar_path, catalogue_path=catalogue_path,
            horizon_sessions=horizon_sessions, holidays=holidays)
        holiday_set = got["holidays"]
        start, end, basis = window_for(now=now, horizon=horizon, kind=kind, expiry=expiry,
                                       horizon_sessions=got["horizon_sessions"], holidays=holiday_set)
        return evaluate(underlying, start, end, now=now, sources=got["sources"], calendar=got["calendar"],
                        universe=got["universe"], holidays=holiday_set, basis=basis, schedule=got["schedule"])
    except Exception as exc:  # noqa: BLE001 - reported as unavailable, never as "no event"
        log.warning("event_check_failed error=%s", type(exc).__name__)
        detail = f"event data unavailable: not computed ({type(exc).__name__})"
        return {"information_only": True, "gate": False, "flag": None, "state": STATE_UNAVAILABLE, "detail": detail,
                "events": [], "coverage": [], "unavailable": [detail], "notes": [],
                "checklist_item": {"id": "event_window", "label": CHECKLIST_LABEL, "state": STATE_UNAVAILABLE,
                                   "detail": detail, "blocks": False}}
