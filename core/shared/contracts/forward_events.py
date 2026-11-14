"""T-3552 (owner 14 Nov 2026, forward event calendar): the dated events ahead of open strategies, each with where it
was read and when, so the forward view (shared.contracts.forward_view) says what is coming and what could not be read.

INFORMATION ONLY: nothing here gates, sizes, approves or places anything. Pure over its inputs; the one reader that
fills it is ideas/ideas/event_check.forward_feed (GET /api/ideas/forward-events), the one caller trades/strategies.

An event record (CONTRACT ``forward_events/1``):
  {event_id, kind, symbol (None = market-wide), effective_at (ISO date), title, source, source_url, published_at,
   retrieved_at, verified, version, revisions: [{effective_at, title, retrieved_at}], details}
A source row: {source, label, status KNOWN | UNKNOWN | NOT_COVERED, reason, source_url, retrieved_at}. A source that
could not be read is UNKNOWN with its reason and is never read as "no event".

Facts and their primary sources (settings registry rows ``core/shared/contracts/forward_events.py``):
* the F&O ban: NSE Clearing "Position Limits" (Market Wide Position Limits, updated 19 Nov 2025, read 14 Nov 2026):
  at the end of each day the aggregate open interest is tested against 95% of the MWPL; above it, from the next day
  trades may only reduce positions; normal trading resumes only once it is at 80% or below,
  https://www.nseclearing.in/risk-management/equity-derivatives/position-limits (SEBI/HO/MRD/TPD-1/P/CIR/2025/79:
  the test runs on Future Equivalent OI). The day's list itself is NSE's fo_secban.csv; nothing here computes MWPL.
* corporate-action adjustment of stock F&O: NSE "Adjustments in case of Corporate Actions" (updated 14 Mar 2023, read
  14 Nov 2026): bonus, rights, merger / de-merger, amalgamation, splits, consolidations, hive-off, warrants and SPNs
  adjust strike, position and market lot of all open positions, carried out after the close of the last cum day;
  dividends at and above 2% of the market value adjust the strike (below 2%: ordinary, no adjustment),
  https://www.nseindia.com/static/products-services/equity-derivatives-corporate-actions-adjustments
* expiries: the daily instrument master (Kite NFO list, the cached catalogue), never a weekday rule.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Iterable

import shared.session
from shared.contracts.kite_names import is_index

CONTRACT = "forward_events/1"
KNOWN, UNKNOWN, NOT_COVERED = "KNOWN", "UNKNOWN", "NOT_COVERED"

BAN_ENTRY_PCT = 95.0   # NSE Clearing Position Limits: end-of-day aggregate OI above 95% of MWPL -> ban from next day
BAN_EXIT_PCT = 80.0    # NSE Clearing Position Limits: normal trading resumes at 80% of MWPL or below
EXTRAORDINARY_DIVIDEND_PCT = 2.0   # NSE corporate-action adjustments: a dividend at / above 2% of price adjusts strikes

NSE_BAN_RULE_URL = "https://www.nseclearing.in/risk-management/equity-derivatives/position-limits"
NSE_ADJUSTMENT_URL = "https://www.nseindia.com/static/products-services/equity-derivatives-corporate-actions-adjustments"

# The sources of the feed, in the order the view lists an UNKNOWN one.
SOURCE_LABELS = {
    "instrument_master": "expiries (Kite instrument list)",
    "fo_ban": "F&O ban list (NSE)",
    "mwpl": "market-wide position limits (NSE Clearing combined OI)",
    "results": "company results and board meetings (NSE filings)",
    "corporate_actions": "corporate actions (NSE)",
    "official_calendar": "RBI policy, Budget and data releases (official calendar)",
    "rbi_mpc": "RBI MPC schedule (RBI press release)",
    "index_rebalances": "index rebalances (NSE Indices notices)",
}
INDEX_REBALANCE_REASON = "NSE Indices rebalance notices are not read by MarketMind (no reader yet)"
BUDGET_REASON = "the Union Budget date is listed only once the Government announces it"

# Stock benefits NSE adjusts (its page's list); a dividend is judged against EXTRAORDINARY_DIVIDEND_PCT.
_ADJUSTING = re.compile(r"\b(bonus|rights?|de-?merger|merger|amalgamation|split|sub-?division|consolidation|hive[- ]?off|"
                        r"warrants?|secured premium notes?|scheme of arrangement)\b", re.I)
_DIVIDEND = re.compile(r"dividend", re.I)
_AMOUNT = re.compile(r"(?:rs\.?|re\.?|inr)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:/-)?\s*per\s+share", re.I)


def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def record(kind: str, *, symbol: str | None, effective_at: date | str, title: str, source: str, source_url: str | None,
           published_at: str | None = None, retrieved_at: str | None = None, verified: bool = True,
           key: str | None = None, details: dict | None = None, version: int = 1,
           revisions: list[dict] | None = None) -> dict:
    """One event record of the contract (the shape every reader serves)."""
    day = _day(effective_at)
    if day is None:
        raise ValueError(f"{kind}: effective_at {effective_at!r} is not a date")
    sym = (symbol or "").upper().strip() or None
    return {"event_id": f"{kind}:{sym or '*'}:{key or day.isoformat()}", "kind": kind, "symbol": sym,
            "effective_at": day.isoformat(), "title": title, "source": source, "source_url": source_url or None,
            "published_at": published_at, "retrieved_at": retrieved_at, "verified": bool(verified),
            "version": int(version), "revisions": list(revisions or []), "details": dict(details or {})}


def source_row(name: str, status: str, *, reason: str | None = None, source_url: str | None = None,
               retrieved_at: str | None = None) -> dict:
    return {"source": name, "label": SOURCE_LABELS.get(name, name), "status": status, "reason": reason,
            "source_url": source_url or None, "retrieved_at": retrieved_at}


def feed(events: Iterable[dict], sources: Iterable[dict], *, as_of: str, until: str | None) -> dict:
    """The answer of the forward-events read: events sorted by date, every source's status."""
    rows = sorted(events, key=lambda e: (e["effective_at"], e["kind"], e.get("symbol") or ""))
    return {"contract": CONTRACT, "as_of": as_of, "until": until, "events": rows, "sources": list(sources),
            "label": "Information only, never a block"}


def unreachable(reason: str, *, as_of: str) -> dict:
    """The feed when the read itself could not be reached: every source UNKNOWN (never "no event")."""
    return feed([], [source_row(name, UNKNOWN, reason=reason) for name in SOURCE_LABELS], as_of=as_of, until=None)


# ── revisions (the store keeps the earlier dates of an event that moved) ─────────────────────────────────────────────
def revise(previous: dict, current: dict) -> dict:
    """``current`` as the next version of ``previous`` (same event, a new date or title): version + 1 and the previous
    date / title appended to its revisions. Unchanged -> ``current`` with the previous version and revisions."""
    old_rev = list(previous.get("revisions") or [])
    old_version = int(previous.get("version") or 1)
    moved = (str(previous.get("date") or previous.get("effective_at")) != str(current.get("date") or current.get("effective_at"))
             or str(previous.get("title") or "") != str(current.get("title") or ""))
    if not moved:
        return {**current, "version": old_version, "revisions": old_rev}
    old_rev.append({"effective_at": str(previous.get("date") or previous.get("effective_at"))[:10],
                    "title": previous.get("title"),
                    "retrieved_at": previous.get("last_seen_at") or previous.get("fetched_at") or previous.get("retrieved_at")})
    return {**current, "version": old_version + 1, "revisions": old_rev}


# ── expiries from the instrument master ──────────────────────────────────────────────────────────────────────────────
def expiries_from_master(catalogue: dict | None, underlyings: Iterable[str], *, start: date, until: date,
                         source_url: str) -> tuple[list[dict], dict]:
    """EXPIRY records of ``underlyings`` between ``start`` and ``until`` from the instrument master (its rows' own
    expiry dates, never a weekday rule). No master or no fetched_at -> no records and the source UNKNOWN."""
    if not isinstance(catalogue, dict) or not catalogue.get("fetched_at") or not isinstance(catalogue.get("rows"), list):
        return [], source_row("instrument_master", UNKNOWN, source_url=source_url,
                              reason="the instrument list is not cached (no rows or no fetch time)")
    wanted = {str(u).upper() for u in underlyings}
    retrieved = str(catalogue["fetched_at"])
    seen: dict[tuple[str, date], set[str]] = {}
    for row in catalogue["rows"]:
        name, day = str(row.get("name") or "").upper(), _day(row.get("expiry"))
        if name in wanted and day is not None and start <= day <= until:
            seen.setdefault((name, day), set()).add(str(row.get("instrument_type") or row.get("segment") or "OPT"))
    events = [record("EXPIRY", symbol=name, effective_at=day, title=f"{name} contracts expire", source="instrument_master",
                     source_url=source_url, retrieved_at=retrieved, details={"from": "instrument master rows"})
              for name, day in sorted(seen, key=lambda k: (k[1], k[0]))]
    return events, source_row("instrument_master", KNOWN, source_url=source_url, retrieved_at=retrieved)


def contracts_in_master(catalogue: dict | None, tradingsymbols: Iterable[str]) -> dict[str, dict | None] | None:
    """Each asked contract -> its master row (strike, lot_size, expiry), or None when the master does not list it;
    None when the master is not held. A contract not asked is not a key (never read as "not listed")."""
    if not isinstance(catalogue, dict) or not isinstance(catalogue.get("rows"), list):
        return None
    out: dict[str, dict | None] = {str(t).upper(): None for t in tradingsymbols if t}
    for r in catalogue["rows"]:
        ts = str(r.get("tradingsymbol") or "").upper()
        if ts in out:
            out[ts] = {"strike": r.get("strike"), "lot_size": r.get("lot_size"),
                       "expiry": str(r.get("expiry") or "")[:10] or None}
    return out


# ── the F&O ban (NSE list + NSE Clearing MWPL levels) ────────────────────────────────────────────────────────────────
def ban_events(day: date, next_session: date, symbols: Iterable[str], *, today_list: dict | None,
               next_list: dict | None, mwpl: dict[str, dict | None] | None, ban_url: str, mwpl_url: str) -> tuple[list[dict], list[dict]]:
    """BAN / BAN_ENTRY / BAN_EXIT records for the stock ``symbols`` and the two sources' rows.
    ``today_list`` / ``next_list``: the stored NSE list of ``day`` / ``next_session`` ({names, fetched_at, source_url})
    or None (not loaded); ``mwpl``: symbol -> the newest NSE Clearing level ({as_of_date, mwpl, futeq_oi,
    no_fresh_positions}) or None. The list is the fact; the MWPL level only says what comes next (BAN_ENTRY above
    BAN_ENTRY_PCT, BAN_EXIT once at BAN_EXIT_PCT or below)."""
    stocks = sorted({str(s).upper() for s in symbols if s and not is_index(s)})
    events: list[dict] = []
    sources = []
    if today_list is None:
        sources.append(source_row("fo_ban", UNKNOWN, source_url=ban_url,
                                  reason=f"no NSE F&O ban list stored for {day.isoformat()}"))
    else:
        sources.append(source_row("fo_ban", KNOWN, source_url=today_list.get("source_url") or ban_url,
                                  retrieved_at=today_list.get("fetched_at") or today_list.get("loaded_at")))
    if mwpl is None:
        sources.append(source_row("mwpl", UNKNOWN, source_url=mwpl_url, reason="no MWPL levels read"))
    else:
        dates = sorted({str(v["as_of_date"]) for v in mwpl.values() if isinstance(v, dict) and v.get("as_of_date")})
        missing = [s for s in stocks if not mwpl.get(s)]
        sources.append(source_row("mwpl", UNKNOWN if missing else KNOWN, source_url=mwpl_url,
                                  retrieved_at=dates[-1] if dates else None,
                                  reason=f"no recent MWPL level for {', '.join(missing)}" if missing else None))
    for sym in stocks:
        banned_today = today_list is not None and sym in set(today_list.get("names") or [])
        banned_next = next_list is not None and sym in set(next_list.get("names") or [])
        common = {"symbol": sym, "source": "fo_ban", "source_url": (today_list or next_list or {}).get("source_url") or ban_url}
        if banned_today:
            events.append(record("BAN", effective_at=day, title=f"{sym} is in today's F&O ban: only trades that reduce "
                                 "the position are allowed", retrieved_at=(today_list or {}).get("fetched_at"), **common))
        if banned_next and not banned_today:
            events.append(record("BAN_ENTRY", effective_at=next_session, title=f"{sym} enters the F&O ban on "
                                 f"{next_session:%a %d %b} (NSE list for that day)",
                                 retrieved_at=(next_list or {}).get("fetched_at"), **common))
        level = (mwpl or {}).get(sym)
        if not isinstance(level, dict):
            continue
        try:
            pct = float(level["futeq_oi"]) / float(level["mwpl"]) * 100
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        shown = int(pct * 10) / 10
        as_of = str(level.get("as_of_date") or "")
        lvl = {"symbol": sym, "source": "mwpl", "source_url": level.get("source_url") or mwpl_url,
               "retrieved_at": level.get("fetched_at") or as_of,
               "details": {"pct_of_mwpl": shown, "as_of": as_of, "entry_pct": BAN_ENTRY_PCT, "exit_pct": BAN_EXIT_PCT}}
        in_ban = banned_today or level.get("no_fresh_positions") is True
        if not in_ban and not banned_next and pct > BAN_ENTRY_PCT:
            events.append(record("BAN_ENTRY", effective_at=next_session, key=f"mwpl:{as_of}",
                                 title=f"{sym} open interest {shown:g}% of the market-wide limit (NSE Clearing, {as_of}): "
                                       f"above {BAN_ENTRY_PCT:g}% it enters the F&O ban on {next_session:%a %d %b}", **lvl))
        elif in_ban and pct <= BAN_EXIT_PCT:
            events.append(record("BAN_EXIT", effective_at=next_session, key=f"mwpl:{as_of}",
                                 title=f"{sym} open interest {shown:g}% of the market-wide limit ({as_of}): at or below "
                                       f"{BAN_EXIT_PCT:g}% normal trading resumes (expected {next_session:%a %d %b}, "
                                       "NSE's list confirms it)", **lvl))
        elif in_ban:
            events.append(record("BAN_STAYS", effective_at=next_session, key=f"mwpl:{as_of}",
                                 title=f"{sym} open interest {shown:g}% of the market-wide limit ({as_of}): the ban "
                                       f"stays until it is at {BAN_EXIT_PCT:g}% or below", **lvl))
    return events, sources


# ── corporate actions ────────────────────────────────────────────────────────────────────────────────────────────────
def classify_action(subject: str, *, price: float | None = None) -> dict:
    """Does NSE adjust stock F&O contracts for this corporate action? {adjusts: True | False | None, why}.
    None = cannot tell (a dividend without the price to judge it against EXTRAORDINARY_DIVIDEND_PCT)."""
    text = str(subject or "")
    if _ADJUSTING.search(text):
        return {"adjusts": True, "why": "NSE adjusts strike and market lot of every open contract for this action"}
    if _DIVIDEND.search(text):
        amount = _AMOUNT.search(text)
        if amount and price and price > 0:
            pct = float(amount.group(1)) / float(price) * 100
            if pct >= EXTRAORDINARY_DIVIDEND_PCT:
                return {"adjusts": True, "why": f"dividend {pct:.1f}% of the price (at or above "
                                                 f"{EXTRAORDINARY_DIVIDEND_PCT:g}%): NSE lowers the strikes by it"}
            return {"adjusts": False, "why": f"ordinary dividend ({pct:.1f}% of the price, below "
                                             f"{EXTRAORDINARY_DIVIDEND_PCT:g}%): no adjustment"}
        return {"adjusts": None, "why": f"dividend: NSE adjusts strikes only at {EXTRAORDINARY_DIVIDEND_PCT:g}% of the "
                                        "price or more (not judged here)"}
    return {"adjusts": False, "why": "not an action NSE adjusts contracts for"}


def corporate_action_events(rows: Iterable[dict], *, prices: dict[str, float] | None = None) -> list[dict]:
    """CORP_ACTION records from the stored NSE corporate-action rows (market_events nse_corporate_actions)."""
    out = []
    for r in rows:
        if r.get("event_type") != "CORP_ACTION" or not r.get("symbol") or _day(r.get("date")) is None:
            continue
        details = dict(r.get("details") or {})
        subject = str(details.get("subject") or r.get("title") or "")
        verdict = classify_action(subject, price=(prices or {}).get(str(r["symbol"]).upper()))
        out.append(record("CORP_ACTION", symbol=r["symbol"], effective_at=r["date"], title=subject or "Corporate action",
                          source="corporate_actions", source_url=r.get("source_url"), published_at=r.get("known_at"),
                          retrieved_at=r.get("last_seen_at") or r.get("fetched_at"), key=f"{r['date']}:{subject[:60]}",
                          version=int(r.get("version") or 1), revisions=r.get("revisions"),
                          details={**details, "record_date": details.get("record_date"), **verdict}))
    return out


# ── the horizon ──────────────────────────────────────────────────────────────────────────────────────────────────────
def horizon_end(day: date, strategies: Iterable[Iterable[dict]], *, next_expiry: date | None = None,
                hold_until: Iterable[date | str | None] = ()) -> date | None:
    """How far ahead the calendar is read: the longest open strategy's remaining life (its last leg expiry or its
    stated hold-until day), and at least the next listed expiry (the instrument master). None when nothing is known."""
    ends = [d for legs in strategies for leg in legs if isinstance(leg, dict)
            for d in [_day(leg.get("expiry"))] if d is not None and d >= day]
    ends += [d for d in (_day(h) for h in hold_until) if d is not None and d >= day]
    if next_expiry is not None and next_expiry >= day:
        ends.append(next_expiry)
    return max(ends) if ends else None


def next_master_expiry(events: Iterable[dict], day: date) -> date | None:
    days = [d for d in (_day(e.get("effective_at")) for e in events if e.get("kind") == "EXPIRY") if d and d >= day]
    return min(days) if days else None


def next_session_after(day: date, schedule=None) -> date:
    return shared.session.next_session(day, schedule=schedule)
