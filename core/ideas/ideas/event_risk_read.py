"""T-3611 step 6: the event inputs of the strategy event risk (shared.contracts.event_risk), one read for several
underlyings. Served as GET /api/ideas/event-risk (forward_events_router: the trades workbench reads it for the held
strategies) and called in-process by the Desk strategy ideas (strategy_ideas/live.py).

Per underlying (each source said when it could not be read, never turned into "no event"):
* ``scheduled``: dated events from today to ``until`` (config/event_calendar.yaml: RBI, MoSPI, FOMC; the market_events
  downloads: the RBI schedule, BLS / BEA / EIA releases, the company's results and board meetings), known at ``now``;
* ``happened``: those dated from ``since`` to now, each with the close before it and the at-the-money IV recorded
  before it (market-data's ATM IV history) when held;
* ``history``: the measured move on past events of the same kind (shared.contracts.event_risk.past_moves over the
  stored day bars of ideas' daily store), per event kind, with its sample size; nothing measured = n 0;
* ``news``: what the AI news store linked to the underlying, known before now (GET /v1/news/context, the step-5 read),
  each event with its first-seen time, official or reported, and the close before it.
Information only: read-only, never a gate.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

import shared.session
from ideas.clock import ist_hhmm
from shared.contracts import event_risk as er
from shared.contracts.kite_names import INDEX_ALIASES, index_spot_name
from shared.session import IST

log = logging.getLogger(__name__)

KINDS = ("MACRO_RELEASE", "RBI_MPC_DECISION", "RESULTS", "BOARD_MEETING")
NEWS_PARALLEL = 8   # UNCALIBRATED technical bound: the most news reads of one event-risk read in flight together


def _store_events(start: date, end: date, now: datetime, events_dir: Path | None) -> tuple[list[dict], str | None]:
    try:
        from market_events.repository import data_dir
        from market_events.service import events_between
        directory = Path(events_dir) if events_dir else data_dir()
        rows = events_between(start, end, as_of=now, event_types=KINDS, directory=directory)
    except Exception as exc:   # noqa: BLE001 - said as unread, never "no event"
        return [], f"market event downloads unreadable ({type(exc).__name__})"
    out = []
    for r in rows:
        d = r.get("details") or {}
        kind = {"RBI_MPC_DECISION": "RBI_POLICY"}.get(r["event_type"], "OTHER" if r["event_type"] == "MACRO_RELEASE"
                                                       else r["event_type"])
        out.append({"date": str(r["date"])[:10], "time": r.get("time") or None, "kind": kind,
                    "release": d.get("release") or ("IN_RBI_MPC" if kind == "RBI_POLICY" else None),
                    "symbol": r.get("symbol"), "label": str(r.get("title") or kind), "source": r.get("source"),
                    "source_url": r.get("source_url")})
    return out, None


def _calendar_events(path: Path | None) -> tuple[list[dict], str | None]:
    from ideas.ideas.event_check import read_calendar
    from shared.contracts import option_facts
    rows, why = read_calendar(path or option_facts.CONFIG_DIR / "event_calendar.yaml")
    out = []
    for e in rows or []:
        for sym in e["symbols"] or [None]:
            out.append({"date": e["date"].isoformat(), "time": None, "kind": e["kind"], "release": e.get("release"),
                        "symbol": sym, "label": e["label"], "source": "official calendar", "source_url": e["source"],
                        "verified": e.get("verified", True)})
    return out, why


def _merge(events: list[dict]) -> list[dict]:
    """One row per (kind key, symbol, date): a store row (it carries the time) wins over the calendar copy."""
    seen: dict[tuple, dict] = {}
    for e in events:
        key = (er.event_key(e), e.get("symbol") or "", e["date"])
        if key not in seen or (e.get("time") and not seen[key].get("time")):
            seen[key] = {**e, "key": er.event_key(e)}
    return sorted(seen.values(), key=lambda e: (e["date"], e["key"]))


def _concerns(e: dict, sym: str) -> bool:
    owner = str(e.get("symbol") or "").upper()
    return not owner or owner == sym


def _bars_of(daily_bars: Callable[[str], list], sym: str) -> tuple[list[dict], str | None]:
    try:
        bars = daily_bars(index_spot_name(sym) or sym)
    except Exception as exc:   # noqa: BLE001 - history and moves are then not measured (said)
        return [], f"stored day bars unreadable ({type(exc).__name__})"
    rows = [{"session": b.session.isoformat(), "open": b.open, "high": b.high, "low": b.low, "close": b.close}
            for b in bars]
    return rows, None if rows else "no stored day bars"


def _close_before(bars: list[dict], day: date, at: str | None, close_of) -> tuple[float | None, date | None]:
    """The close before the event's reacting session and that session (event_risk.reaction)."""
    sessions = [date.fromisoformat(b["session"]) for b in bars]
    prev, window, _ = er.reaction(sessions, day, er.hm(at), close_of(day))
    if prev is None:
        return None, None
    return float(bars[prev]["close"]), sessions[window[0]] if window else None


def _news(read: Callable[[str], dict | None] | None, sym: str) -> dict:
    if read is None:
        return {"state": "UNAVAILABLE", "reason": "news is not set up on this machine", "events": []}
    body = read(sym)
    if body is None:
        return {"state": "UNAVAILABLE", "reason": "the AI news service did not answer", "events": []}
    status = body.get("store_status") or "UNAVAILABLE"
    events = []
    for e in body.get("events") or []:
        first = (e.get("evidence") or [{}])[0]
        events.append({"title": first.get("title") or e.get("event_type"), "url": first.get("url"),
                       "official": e.get("credibility") == "OFFICIAL", "first_seen_at": e.get("first_seen_at"),
                       "status": e.get("status"), "severity": e.get("severity"),
                       "unverified_breaking": bool(e.get("unverified_breaking"))})
    return {"state": status, "reason": body.get("store_reason"), "events": events}


def _news_all(read: Callable[[str], dict | None] | None, names: list[str]) -> dict[str, dict]:
    """T-4199 (live 21 Nov 2026: GET /api/ideas/event-risk 300 ms for three names, 1.3 s p95): each name's news context is an
    HTTP read to the AI service, asked one name after the other inside the loop, so their waits added. They are independent
    reads of one question, asked together (at most NEWS_PARALLEL at once); the same answers in the same order."""
    if read is None or len(names) < 2:
        return {sym: _news(read, sym) for sym in names}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(NEWS_PARALLEL, len(names)), thread_name_prefix="event-risk-news") as pool:
        return dict(zip(names, pool.map(lambda sym: _news(read, sym), names)))


def inputs(symbols: list[str], until: date, since: datetime, now: datetime, *, daily_bars: Callable[[str], list],
           news: Callable[[str], dict | None] | None, iv_before: Callable[[str, date], float | None] | None,
           cfg: dict, events_dir: Path | None = None, calendar_path: Path | None = None, schedule=None) -> dict:
    """The event_risk_inputs answer: {contract, as_of, symbols: {SYM: {state, reason, unread, scheduled, happened,
    history, news}}}."""
    sched = schedule or shared.session.load()
    today = now.astimezone(IST).date()
    first = min(since.astimezone(IST).date(), today) - timedelta(days=int(cfg["event_risk"]["history_days"]))
    stored, store_why = _store_events(first, until, now, events_dir)
    calendar, cal_why = _calendar_events(calendar_path)
    events = _merge(stored + calendar)
    unread = [w for w in (store_why, cal_why) if w]

    def close_of(day: date):
        return shared.session.fetch_end(day, schedule=sched).time()

    out: dict[str, dict] = {}
    names = sorted({s.upper().strip() for s in symbols if s and s.strip()})
    news_of = _news_all(news, names)   # T-4199: the names' news reads go out together, not one after the other
    iv_seen: dict[tuple, float | None] = {}
    for sym in names:
        mine = [e for e in events if _concerns(e, sym)
                and not (sym in INDEX_ALIASES and e["kind"] in ("RESULTS", "BOARD_MEETING"))]
        scheduled = [e for e in mine if today.isoformat() <= e["date"] <= until.isoformat()]
        bars, bars_why = _bars_of(daily_bars, sym)
        happened = []
        for e in mine:
            day = date.fromisoformat(e["date"])
            at = datetime.combine(day, er.hm(e.get("time")) or datetime.min.time(), IST)
            untimed_ok = e.get("time") is None and since.astimezone(IST).date() <= day < today
            if not (untimed_ok or (e.get("time") and since <= at <= now)):
                continue
            close, session = _close_before(bars, day, e.get("time"), close_of)
            if iv_before and session and (sym, session) not in iv_seen:   # T-4199: one IV read per name and session, not per event
                iv_seen[(sym, session)] = iv_before(sym, session)
            iv = iv_seen.get((sym, session)) if iv_before and session else None
            happened.append({**e, "at": at.isoformat() if e.get("time") else None, "close_before": close,
                             "atm_iv_before": iv})
        keys = {e["key"] for e in scheduled}
        history = {}
        for key in keys:
            past = [e for e in mine if e["key"] == key and e["date"] < today.isoformat()]
            history[key] = er.summary(er.past_moves(bars, past, close_of=close_of))
        news_part = news_of[sym]
        for n in news_part["events"]:
            seen = er.moment(n.get("first_seen_at"))
            if seen is not None:
                n["close_before"], _ = _close_before(bars, seen.astimezone(IST).date(), ist_hhmm(seen), close_of)
        why = unread + ([f"day bars: {bars_why}"] if bars_why else [])
        out[sym] = {"state": "PARTIAL" if why else "OK", "reason": None, "unread": why, "scheduled": scheduled,
                    "happened": happened, "history": history, "news": news_part}
    return {"contract": er.CONTRACT, "as_of": now.isoformat(), "until": until.isoformat(), "symbols": out,
            "information_only": True}


# ── the production reads (the route and the Desk ideas pass these; tests pass fakes) ─────────────────────────────────
def news_reader(now: datetime) -> Callable[[str], dict | None] | None:
    """The step-5 news context read at ``now`` (None: no AI client token on this machine)."""
    from ideas.alerts import news_context
    if not news_context.configured():
        return None
    return lambda sym: news_context.fetch(now.isoformat(), sym, None)


def iv_reader(timeout_s: float) -> Callable[[str, date], float | None]:
    """The ATM IV market-data recorded for the last session before ``day`` (None when not recorded or unread)."""
    def read(sym: str, day: date) -> float | None:
        import httpx

        from ideas.loopback_url import market_data_url
        from shared.contracts import market_data_client as mdc
        try:
            r = httpx.get(mdc.atm_iv_history_url(market_data_url()), params={"symbol": sym, "before": day.isoformat()},
                          timeout=timeout_s)
            r.raise_for_status()
            rows = [x for x in (r.json() or {}).get("days") or [] if isinstance(x, dict) and "atm_iv" in x]
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("event_risk_iv_unread error=%s", type(exc).__name__)
            return None
        return float(rows[-1]["atm_iv"]) if rows else None
    return read
