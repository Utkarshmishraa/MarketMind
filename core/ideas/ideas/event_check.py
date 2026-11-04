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

import shared.session
from ideas.clock import IST

log = logging.getLogger(__name__)

STATE_EVENT, STATE_UNAVAILABLE, STATE_NONE = "EVENT_IN_WINDOW", "UNAVAILABLE", "NO_EVENT_FOUND"
FLAG = "EVENT_IN_WINDOW"
RESULTS_SOURCES = ("nse_board_meetings", "nse_event_calendar")
FORWARD_RESULTS_SOURCE = "nse_event_calendar"   # T-848: the only RESULTS source that covers the whole window
RBI_SOURCE = "rbi_mpc"
CALENDAR_KINDS = ("RBI_POLICY", "BUDGET", "RESULTS", "OTHER")
# Index underlyings: results are a single-company event, so they do not apply to the index itself.
# T-905 / SSOT-02: every alias form from the one index-name home (the old copy missed "NIFTY FIN SERVICE", "NIFTY BANK")
from shared.contracts.kite_names import INDEX_ALIASES as INDEX_UNDERLYINGS  # noqa: E402
CHECKLIST_LABEL = "Results / RBI policy / Budget in the window"


def _aware(value: Any) -> datetime | None:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=IST)


def _is_trading_day(day: date, holidays: set[str]) -> bool:
    return shared.session.may_be_session(day, holidays)   # T-1613: the one counting rule (special sessions count)


def add_trading_days(start: date, n: int, holidays: set[str]) -> date:
    day = start
    while n > 0:
        day += timedelta(days=1)
        if _is_trading_day(day, holidays):
            n -= 1
    return day


def _session_after(day: date, holidays: set[str], schedule=None) -> date:
    """T-2777: the first session after a results date (the one session counting rule, shared.session)."""
    return shared.session.next_session(day, holidays, schedule)


def fresh_since(now: datetime, holidays: set[str], schedule=None) -> datetime:
    """The close of the trading session before today (IST): a download at or after it is fresh."""
    day = now.astimezone(IST).date() - timedelta(days=1)
    while not _is_trading_day(day, holidays):
        day -= timedelta(days=1)
    # T-492: the cash-market close of that day from config/session_schedule.yaml (CM_NONCAS continuous close: 15:30
    # in both eras, NSE/CMTR/74466); 23:59 when no era covers the day (never fresher than the real close).
    close = (schedule or shared.session.load()).close_time(day, "CM_NONCAS") or time(23, 59)
    return datetime.combine(day, close, IST)


def window_for(*, now: datetime, horizon: str | None, kind: str | None, expiry: date | None,
               horizon_sessions: dict[str, int], holidays: set[str]) -> tuple[date, date, str]:
    """(from, to, basis). Options: up to the contract's expiry (an event before expiry moves its premium).
    FLASH / SHORT_TERM: today plus the horizon's `max_sessions` (config/ideas.yaml). Anything else: today only.
    T-2777: a symbol's results dated before ``from`` still flag when the session after them falls inside the window
    (``evaluate``), so the morning after an after-hours result is annotated; the window's dates stay as returned."""
    today = now.astimezone(IST).date()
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
        stamp = success.astimezone(IST).strftime("%d %b %H:%M IST")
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
                if event.get("event_type") != "RESULTS" or str(event.get("symbol") or "").upper() != sym:
                    continue
                title = str(event.get("title") or "Financial results")
                if start <= day <= end:
                    hit("RESULTS", day, title, name, str(event.get("source_url") or ""), sym)
                elif day < start <= _session_after(day, holidays, schedule) <= end:
                    # T-2777: results often come during or after market hours, so the next session moves most (2.7x
                    # a normal day on our data, local-data/reviews/2026-11-05-news-impact.txt): flagged, never blocked
                    hit("RESULTS", day, f"{title} (the window holds the session after)", name,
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
    from shared.contracts import option_facts
    config = me_store.load_config()
    directory = Path(events_dir) if events_dir else me_store.data_dir(config)
    sources = {name: _read_json(directory / f"{name}.json") for name in (*RESULTS_SOURCES, RBI_SOURCE)}
    catalogue = catalogue_path or me_store.resolve(config.get("kite_catalogue_file") or "")
    holiday_set = option_facts.holidays() if holidays is None else holidays
    if horizon_sessions is None:
        # T-1597: the one source of the live time limit (ideas.yaml equity.flash / equity.short_term max_sessions); the
        # old top-level params.get("flash") read found nothing, so every Flash / Short Term window shrank to today only
        from ideas.ideas.lifecycle import time_limit_sessions
        from ideas.ideas.params import load_params
        params = load_params()
        horizon_sessions = {h: time_limit_sessions(h, params) for h in ("FLASH", "SHORT_TERM")}
    return {"sources": sources, "holidays": holiday_set, "horizon_sessions": horizon_sessions,
            "calendar": read_calendar(calendar_path or option_facts.CONFIG_DIR / "event_calendar.yaml"),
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


# -- T-2684: the market's dated events for the Dashboard Events card ---------------------------------------------------
# The premarket plan read only config/event_calendar.yaml, so the card stayed empty on every day without an RBI date.
# The card now lists, each with its source: the official calendar entries (config/event_calendar.yaml: RBI, MoSPI,
# FOMC with URL + retrieved date), what the market_events downloads hold (Kite-listed F&O expiries, NSE results /
# board meetings of F&O stocks, the RBI schedule) and the exchange calendar (NSE holidays and served special sessions
# such as Muhurat, shared.session). Nothing is inferred: an expiry is a date Kite lists, a holiday one NSE lists.
DAY_EVENTS_STORE_DAYS = 60     # calendar days of downloads read ahead (covers a whole month for weekly / monthly words)
DAY_EVENTS_COMPANIES = 6       # company names spelt out on one results row (display only)
STORE_SOURCE_WORDS = {"kite_expiries": "Kite instrument list", "nse_event_calendar": "NSE event calendar",
                      "nse_board_meetings": "NSE board meetings", "rbi_mpc": "RBI MPC schedule (press release)"}


def read_day_store(start: date, now: datetime, events_dir: Path | None = None) -> tuple[list[dict] | None, str | None]:
    """The market_events downloads dated from ``start`` for DAY_EVENTS_STORE_DAYS, as known at ``now`` (no look-ahead).
    (None, reason) when the store cannot be read or holds no download."""
    try:
        from market_events import store as me_store
        directory = Path(events_dir) if events_dir else me_store.data_dir()
        if not me_store.EventStore(directory).sources():
            return None, "no market event downloads are stored (the nightly market_events download has not run here)"
        return me_store.events_between(start, start + timedelta(days=DAY_EVENTS_STORE_DAYS), as_of=now,
                                       directory=directory), None
    except Exception as exc:   # noqa: BLE001 - display input: unreadable is said, never "no event"
        return None, f"market event downloads unreadable ({type(exc).__name__})"


def _host(url: str) -> str:
    from urllib.parse import urlsplit
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _expiry_words(event: dict, expiries: dict[str, list[date]], day: date) -> str:
    """'NIFTY weekly options expiry' / 'NIFTY monthly options expiry': monthly = the last expiry Kite lists for that
    underlying in its calendar month (the store is read a whole month ahead, so the month is complete)."""
    sym = str(event.get("symbol") or "")
    if not sym:
        return str(event.get("title") or "Stock options expiry")
    month = [d for d in expiries.get(sym, []) if (d.year, d.month) == (day.year, day.month)]
    kind = "monthly" if month and day == max(month) else "weekly"
    at = f" (trading stops {event['time']} IST)" if event.get("time") else ""
    return f"{sym} {kind} options expiry{at}"


def day_events(start: date, end: date, *, calendar: list[dict] | None, store_rows: list[dict] | None,
               schedule: Any = None, exchange: bool = True) -> list[dict]:
    """Every dated event from ``start`` to ``end`` (inclusive), sorted, each {date, kind, label, symbols, source,
    source_url}. Pure apart from the default session schedule (``exchange=False``: no holiday / special-session rows,
    the schedule is not read). F&O ban rows are not events here (the plan shows the ban list on its own row); an RBI
    decision in both the calendar and the RBI download is listed once."""
    sched = (schedule or shared.session.load()) if exchange else None
    out: list[dict] = []

    def in_window(d: date) -> bool:
        return start <= d <= end

    for e in calendar or []:
        if not isinstance(e.get("date"), date) or not in_window(e["date"]):
            continue
        url = str(e.get("source") or "")
        unverified = e.get("verified") is False
        words = (_host(url) or "config/event_calendar.yaml") + (f", read {e['retrieved']}" if e.get("retrieved") else "")
        out.append({"date": e["date"], "kind": e.get("kind") or "OTHER",
                    "label": str(e.get("label") or "") + (" (UNVERIFIED: the official page could not be opened)" if unverified else ""),
                    "symbols": list(e.get("symbols") or []), "source": f"official calendar ({words})",
                    "source_url": url if url.startswith("https://") else None})
    rbi_days = {e["date"] for e in out if e["kind"] == "RBI_POLICY"}
    rows = store_rows or []
    expiries: dict[str, list[date]] = {}
    for r in rows:
        if r.get("event_type") == "EXPIRY" and r.get("symbol"):
            expiries.setdefault(str(r["symbol"]), []).append(date.fromisoformat(str(r["date"])[:10]))
    companies: dict[tuple[date, str], list[dict]] = {}
    for r in rows:
        try:
            day = date.fromisoformat(str(r.get("date"))[:10])
        except ValueError:
            continue
        if not in_window(day):
            continue
        kind, source = r.get("event_type"), str(r.get("source") or "")
        words = STORE_SOURCE_WORDS.get(source, source)
        if kind == "EXPIRY":
            out.append({"date": day, "kind": "EXPIRY", "label": _expiry_words(r, expiries, day),
                        "symbols": [], "source": words, "source_url": r.get("source_url") or None})
        elif kind == "RBI_MPC_DECISION" and day not in rbi_days:
            out.append({"date": day, "kind": "RBI_POLICY", "label": str(r.get("title") or "RBI MPC policy decision"),
                        "symbols": [], "source": words, "source_url": r.get("source_url") or None})
        elif kind in ("RESULTS", "BOARD_MEETING") and r.get("symbol"):
            companies.setdefault((day, kind), []).append(r)
    for (day, kind), group in companies.items():
        names = sorted({str(r["symbol"]).upper() for r in group})
        more = len(names) - DAY_EVENTS_COMPANIES
        shown = ", ".join(names[:DAY_EVENTS_COMPANIES]) + (f" +{more} more" if more > 0 else "")
        title = "Results" if kind == "RESULTS" else "Board meetings"
        srcs = sorted({STORE_SOURCE_WORDS.get(str(s), str(s)) for r in group for s in (r.get("sources") or [r.get("source")])})
        out.append({"date": day, "kind": kind, "label": f"{title} (F&O stocks): {shown}", "symbols": [],
                    "companies": names, "source": ", ".join(srcs), "source_url": group[0].get("source_url") or None})
    day = start
    while sched is not None and day <= end:
        special = sched.special_session(day)
        if special is not None:
            span = f" {special.span[0]:%H:%M}-{special.span[1]:%H:%M} IST" if special.span else ""
            out.append({"date": day, "kind": "SPECIAL_SESSION", "label": f"{special.name}: special trading session{span}",
                        "symbols": [], "source": "NSE circular (session schedule)",
                        "source_url": (special.sources or (None,))[0]})
        elif shared.session.is_holiday(day, schedule=sched):   # a weekday that is not a session (never a weekend)
            out.append({"date": day, "kind": "HOLIDAY", "label": "NSE trading holiday (market closed)", "symbols": [],
                        "source": "NSE holiday circular (exchange calendar)",
                        "source_url": (sched.holiday_sources or (None,))[0]})
        day += timedelta(days=1)
    return sorted(out, key=lambda e: (e["date"], e["kind"] != "SPECIAL_SESSION", e["label"]))
