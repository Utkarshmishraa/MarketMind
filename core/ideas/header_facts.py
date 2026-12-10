"""T-2509 F4 / F5 (design docs/designs/T-2507-one-job-per-page.md 8.1 "Readiness" and "Data freshness covers prices and
capture in one header chip"): the header's two server-built facts, served on ``GET /api/ideas/operations/board`` as
``header.readiness`` and ``header.data``. ONE computation (here, on the server): the header chips (Ready, Kite) and
System > Health read these, never a second copy in the browser.

``readiness(items)`` -> {state READY|FIX, count, worst {id, words, fix_href}, items[]}. Items (the Health ids, the same
order as the Health screen's Trading readiness and Automation areas): Kite with its expiry (and the machine role: a dev
PC never logs in, by design), the F&O ban list (with the fetch attempts and the next automatic try), the session
calendar (with the coming expiries, the holidays ahead and a special session's cited MIS square-off), today's data
(prices and capture), market data (the data service and its age), the start-of-day cash read (read or not, never the
figure), services, nightly jobs, the session recorder and the machine's memory (T-3202). Each item is {id, title, level act|watch|info, words, fix_href}
plus ``lines`` (detail for the Health drawer) where it has them; ``act`` items are "to fix" (state FIX), ``watch`` items
do not stop READY. T-2514: the market, cash, recorder and calendar-detail rules are the ones the web computed until
T-2509 W (core/web/lib/readiness.ts marketItem, cashCheck, sessionChecks, calendarCheck, banCheck before a86e0eb92),
with the same pass rules, levels and words. Nothing here approves, sizes, sends or orders anything.

``data_freshness(...)`` -> {prices_age_seconds, budget_seconds, capture OK|GAP|RESTING|DOWN, capture_reason, as_of,
market_open}: the prices age is the collector's last tick age (data collection view ``ticks.last_tick_age_s``), judged
against the one quote stale limit (ideas.yaml monitoring.quote_stale_seconds) only while the market trades; capture
from the collector / market-data cards, the rest cycle's state and today's data-collection verdicts. Time only through
shared.session (the one session owner) and the board's own status context; off-market the last good values are served
as they are, labelled by ``market_open``.

Pure: every input is passed in (the board gathers them).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any
from shared.contracts.numeric import finite_number as _num

READY, FIX = "READY", "FIX"
ACT, WATCH, INFO = "act", "watch", "info"
OK, GAP, RESTING, DOWN = "OK", "GAP", "RESTING", "DOWN"
NOT_AVAILABLE = "not available"
# where each item's fix lives (T-3409: System > Kite and accounts, or a card of System > Health: the jobs and the
# F&O ban-list loader joined Health)
FIX_HREF = {"kite": "/system?view=kite", "ban": "/system#ban", "cal": "/system#jobs-chain",
            "data": "/system", "market": "/system", "cash": "/system?view=kite",
            "services": "/system", "jobs": "/system#jobs-chain", "rec": "/system", "machine": "/system"}
TITLES = {"kite": "Kite login", "ban": "F&O ban list", "cal": "Session calendar", "data": "Today's data",
          "market": "Market data", "cash": "Start-of-day cash read", "services": "Services", "jobs": "Nightly jobs",
          "rec": "Session recorder", "machine": "Machine memory"}
LIVE_DATASETS = ("ticks", "bars_1m")
DEV = "dev"
_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
HOLIDAY_LOOKAHEAD_DAYS = 14


def _item(item_id: str, level: str, words: str, lines: list[str] | None = None, *, glance: str) -> dict[str, Any]:
    """One readiness item. ``words`` = the full sentence (the Health drawer); ``glance`` = its short state for the card
    face (T-2532, owner 31 Oct "rows of sentences": a short answer per item, the sentence one click away): a few plain
    words, at most the web's layout glanceWords."""
    out = {"id": item_id, "title": TITLES[item_id], "level": level, "words": words, "glance": glance,
           "fix_href": FIX_HREF[item_id]}
    return {**out, "lines": lines} if lines else out


def _ist(value: Any) -> datetime | None:
    import shared.session
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return stamp.astimezone(shared.session.IST) if stamp.tzinfo else None


def _clock(value: Any, seconds: bool = False) -> str:
    """HH:MM (or HH:MM:SS) IST of an ISO time; '' when unreadable."""
    stamp = _ist(value)
    return stamp.strftime("%H:%M:%S" if seconds else "%H:%M") if stamp else ""


def _day(iso: Any) -> str:
    """"Tue 3 Nov" of an ISO day (the web's dayLabel words)."""
    try:
        d = iso if isinstance(iso, date) else date.fromisoformat(str(iso))
    except ValueError:
        return ""
    return f"{_DAY_NAMES[d.weekday()]} {d.day} {_MONTHS[d.month - 1]}"


def _nse_date(iso: Any) -> str:
    """"08-OCT-2026", the way NSE's fo_secban.csv header writes a trade date."""
    text = str(iso or "")
    return f"{text[8:10]}-{_MONTHS[int(text[5:7]) - 1].upper()}-{text[:4]}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else ""


def _duration(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    return f"{s // 3600} h {s % 3600 // 60} min" if s % 3600 // 60 else f"{s // 3600} h"


def _short_age(seconds: float) -> str:
    """The coarse age of a glance: "40 s", "12 min", "23 h"."""
    s = max(0, int(round(seconds)))
    return f"{s} s" if s < 60 else f"{s // 60} min" if s < 3600 else f"{s // 3600} h"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _minutes(hhmm: Any) -> int | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(hhmm or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


# ── items ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def kite_item(kite: dict | None, now: datetime, machine: str | None = None) -> dict[str, Any]:
    """The Kite login with its expiry (the next 06:00 IST, shared.contracts.kite_session). ``state`` is the one Kite
    reading the header chip and the Kite tab word (connected / expired / unconfigured / unverified / unknown / dev).
    ``machine`` = shared/machine_role.py's role: a dev PC never logs in (one Kite session per API key: a login there
    would log the live machine out), so there it is information, never a fix (the old web's "Dev PC: no login")."""
    from shared.contracts.kite_session import token_valid_until
    if machine == DEV:
        return {**_item("kite", INFO, "Dev PC: no Kite login, by design", glance="Dev PC"), "state": "dev", "machine": DEV}
    state = (kite or {}).get("state")
    extra = {"machine": machine}
    if state == "connected":
        until = token_valid_until(now)
        return {**_item("kite", INFO, f"Kite OK until {until:%H:%M}", glance=f"OK until {until:%H:%M}"), "state": state, "valid_until": until.isoformat(),
                **extra}
    if state == "expired":
        return {**_item("kite", ACT, "Kite login needed: the token has expired", glance="Log in"), "state": state, **extra}
    if state == "unconfigured":
        return {**_item("kite", ACT, "Kite not set up on this machine", glance="Not set up"), "state": state, **extra}
    if state == "unverified":
        return {**_item("kite", WATCH, "Kite login not checked yet today", glance="Not checked"), "state": state, **extra}
    return {**_item("kite", WATCH, f"Kite state not known ({(kite or {}).get('reason') or 'no answer'})",
                         glance="Not known"),
            "state": "unknown", **extra}


_TRIGGER = {"TIMER": "timer", "BATCH": "nightly job", "RETRY": "Retry NSE fetch"}


def attempt_line(a: dict) -> str:
    """One recorded ban-list fetch attempt: "HH:MM timer: FAILED (ReadTimeout) · file trade date 30-OCT-2026"."""
    file = f" · file trade date {_nse_date(a.get('file_trade_date'))}" if a.get("file_trade_date") else ""
    count = a.get("count")
    names = f" · {_plural(count, 'name')}" if a.get("status") == "OK" and isinstance(count, int) else ""
    error = f" ({a['error']})" if a.get("error") else ""
    return (f"{_clock(a.get('attempted_at')) or '--:--'} {_TRIGGER.get(a.get('trigger'), a.get('trigger') or 'attempt')}: "
            f"{a.get('status') or 'UNKNOWN'}{error}{file}{names}")


def next_try(now: datetime | None, slots: list | None, cutoff: str | None) -> str:
    """" · next automatic try HH:MM (that one is for the next trading day)" from the jobs' ban-list slots
    (batches.yaml loop.ban_list_slots_ist, served by config_context ``banSlots``); '' when none is left today."""
    import shared.session
    if now is None or not slots:
        return ""
    local = now.astimezone(shared.session.IST)
    minute = local.hour * 60 + local.minute
    slot = next((s for s in slots if (_minutes(s) or -1) > minute), None)
    if slot is None:
        return ""
    later = cutoff is not None and _minutes(cutoff) is not None and _minutes(slot) >= _minutes(cutoff)
    return f" · next automatic try {slot}{' (that one is for the next trading day)' if later else ''}"


def ban_item(ban: dict | None, error: str | None = None, *, now: datetime | None = None, slots: list | None = None,
             cutoff: str | None = None) -> dict[str, Any]:
    """Today's F&O ban list (ban_list.ban_state: PASS / N/A fine, WARN previous day's list, FAIL none). Not loaded:
    the recorded fetch attempts are its lines and the words name the next automatic try."""
    check = (ban or {}).get("check")
    if check == "PASS":
        names = ((ban or {}).get("list") or {}).get("count")
        return _item("ban", INFO, "Ban list loaded" + (f" ({names} names)" if isinstance(names, int) else ""),
                     glance=_plural(names, "name") if isinstance(names, int) else "Loaded")
    if check == "N/A":
        return _item("ban", INFO, "Ban list not needed today", glance="Not needed")
    if check not in ("WARN", "FAIL"):
        return _item("ban", WATCH, f"Ban list not read ({error or 'no answer'})", glance="Not read")
    attempts = [a for a in (ban or {}).get("attempts") or [] if isinstance(a, dict)]
    lines = [attempt_line(a) for a in attempts] or ["no fetch attempt recorded since the previous evening"]
    wait = _num(((ban or {}).get("retry") or {}).get("wait_seconds")) or 0
    if wait > 0:
        lines.append(f"Retry NSE fetch possible in {int(wait)} s (one request at a time keeps NSE from blocking this "
                     "machine)")
    after = next_try(now, slots, cutoff)
    if check == "WARN":
        return _item("ban", WATCH, ((ban or {}).get("reason") or "Using the previous trading day's ban list") + after,
                     lines, glance="Yesterday's list")
    return _item("ban", ACT, "Ban list missing: stock-option ideas are held" + after, lines, glance="Missing")


def expiry_kind(expiries: list, iso: str) -> str:
    """"weekly" / "monthly" from Kite's own expiry list: the last listed expiry of a calendar month is the monthly."""
    same = sorted(e for e in expiries or [] if str(e)[:7] == str(iso)[:7])
    return "monthly" if same and same[-1] == iso else "weekly"


_MIS_SEGMENTS = (("fo", "F&O contracts"), ("cas_stocks", "stocks with F&O"), ("non_cas_stocks", "other stocks"))


def mis_citation(mis: dict) -> str:
    """"Zerodha bulletin 461711, checked 29 Oct 2026" from the first evidence row of config_context misToday."""
    e = ((mis or {}).get("evidence") or [{}])[0]
    n = re.search(r"/bulletin/(\d+)", str(e.get("url") or ""))
    try:
        d = date.fromisoformat(str(e.get("retrieved")))
        when = f"{d.day} {_MONTHS[d.month - 1]} {d.year}"
    except ValueError:
        when = e.get("retrieved") or ""
    return f"{f'Zerodha bulletin {n.group(1)}' if n else 'Zerodha notice'}{f', checked {when}' if when else ''}"


def special_mis_line(mis: dict | None, name: str) -> str:
    """A special session's MIS line: each segment's cited time, or not known (never the regular-day time, T-2180)."""
    if not mis or not any(mis.get(k) for k, _ in _MIS_SEGMENTS):
        return (f"Zerodha MIS square-off today ({name}): {NOT_AVAILABLE} · Zerodha has not published MIS square-off "
                "times for this session; do not assume the regular-day times")
    parts = " · ".join(f"{label} {mis.get(k) or NOT_AVAILABLE}" for k, label in _MIS_SEGMENTS)
    return f"Zerodha MIS square-off today ({name}): {parts} ({mis_citation(mis)})"


def calendar_detail(today: date, schedule: Any, contracts: dict | None, contracts_error: str | None,
                    facts: dict | None) -> dict[str, Any]:
    """{lines, expiring} of a verified trading day: the coming expiry per option underlying (Kite's instrument list,
    never inferred) with the trading sessions left after today, the expiry day counted (T-2849: the Trades card's one
    count, shared.session.trading_sessions_to_expiry), the holidays in the next two weeks
    with the session after each, the expiring-today line (plan exit, Zerodha MIS, F&O close) and a special session's
    cited MIS square-off (config_context ``misToday``)."""
    import shared.session
    f = facts or {}
    lines: list[str] = []
    expiring: list[str] = []
    rows = (contracts or {}).get("symbols") if isinstance((contracts or {}).get("symbols"), dict) else None
    iso = today.isoformat()
    if rows is None:
        lines.append(f"expiries {NOT_AVAILABLE} · contract facts unreadable ({contracts_error or 'no answer'})")
    else:
        for row in sorted(rows.values(), key=lambda r: str(r.get("symbol"))):
            near, sym = row.get("nearest_expiry"), row.get("symbol")
            if not near:
                lines.append(f"{sym}: expiry {NOT_AVAILABLE} ({row.get('state') or 'no facts'})")
                continue
            if near == iso:
                expiring.append(str(sym))
            expiries = [str(e) for e in row.get("expiries") or []]
            # T-2849: the one count (shared.session.trading_sessions_to_expiry, as the Trades card): today not counted
            days = None if near < iso else shared.session.trading_sessions_to_expiry(
                today, date.fromisoformat(near), schedule=schedule, holidays=schedule.closed_days())
            after = next(iter(sorted(e for e in expiries if e > near)), None)
            lines.append(f"{sym} {expiry_kind(expiries, near)} {_day(near)}"
                         + (f" · {_plural(days, 'trading session')} left after today (expiry day counted)"
                            if days is not None and near > iso else "")
                         + (f" · then {expiry_kind(expiries, after)} {_day(after)}" if after else "")
                         + (f" · facts {row.get('state')}" if row.get("state") and row.get("state") != "FRESH" else ""))
        lines.append(f"minimum days to expiry {f.get('minDaysToExpiry') if f.get('minDaysToExpiry') is not None else NOT_AVAILABLE} "
                     "counts calendar days, not trading days")
    for n in range(1, HOLIDAY_LOOKAHEAD_DAYS + 1):
        d = today + timedelta(days=n)
        if schedule.day_state(d) == "HOLIDAY":
            lines.append(f"{_day(d)} is an exchange holiday · next session after it "
                         f"{_day(shared.session.next_session(d, schedule=schedule))}")
    special = schedule.special_session(today)
    mis = f.get("misToday") if isinstance(f.get("misToday"), dict) and f["misToday"].get("day") == iso else None
    if expiring:
        close = schedule.close_time(today, "FO")
        name = getattr(special, "name", "") or "this special session"
        mis_text = (f.get("misFo") or NOT_AVAILABLE) if special is None \
            else f"{mis['fo']} ({mis_citation(mis)})" if mis and mis.get("fo") \
            else f"{NOT_AVAILABLE} (Zerodha has not published MIS square-off times for {name})"
        min_days = f.get("minDaysToExpiry") if f.get("minDaysToExpiry") is not None else NOT_AVAILABLE
        lines.insert(0, f"{', '.join(expiring)} expires today · no fresh entry on expiring contracts (minimum days to "
                        f"expiry {min_days}) · plan exit {f.get('planExit') or NOT_AVAILABLE} · Zerodha MIS {mis_text} · "
                        f"F&O close {close.strftime('%H:%M') if close else NOT_AVAILABLE}")
    if special is not None:
        lines.append(special_mis_line(mis, getattr(special, "name", "") or "special session"))
    return {"lines": lines, "expiring": expiring}


def calendar_item(day_state: str | None, coverage: dict | None, *, detail: dict | None = None,
                  next_session: date | None = None) -> dict[str, Any]:
    """The session calendar for today (shared.session day_state; coverage = Schedule.coverage, T-766); ``detail`` =
    calendar_detail of a verified trading day (lines; an expiry today is named in the words)."""
    cov = coverage or {}
    if day_state in (None, "UNKNOWN", "SPECIAL_PENDING", "UNVERIFIED"):
        words = cov.get("detail") if cov.get("state") == "BLOCK" else None   # T-3373: name the missing year's list
        return _item("cal", ACT, words or "Session calendar not verified for today: no new alerts", glance="Not verified")
    if cov.get("state") == "BLOCK":
        return _item("cal", ACT, cov.get("detail") or "Holiday calendar not verified", glance="Not verified")
    lines = (detail or {}).get("lines") or None
    if cov.get("state") == "WARN":
        through = cov.get("through")   # T-3373: the row names the missing year, not only that the calendar ends
        glance = f"{int(through[:4]) + 1} list missing" if through else "Ends soon"
        return _item("cal", WATCH, cov.get("detail") or "Holiday calendar ends soon", lines, glance=glance)
    words = {"OPEN": "Calendar verified: a trading day", "WEEKEND": "Calendar verified: weekend",
             "HOLIDAY": "Calendar verified: exchange holiday"}.get(day_state, "Calendar verified")
    glance = {"OPEN": "Trading day", "WEEKEND": "Weekend", "HOLIDAY": "Holiday"}.get(day_state, "Verified")
    if day_state in ("WEEKEND", "HOLIDAY") and next_session is not None:
        words += f" · next session {_day(next_session)}"
        glance = f"Opens {_day(next_session)}"
    expiring = (detail or {}).get("expiring") or []
    if expiring:
        words += f" · {', '.join(expiring)} expires today"
        glance = "Expiry today"
    return _item("cal", INFO, words, lines, glance=glance)


def data_item(data: dict) -> dict[str, Any]:
    """Today's data: the capture state (header.data). The data service and its age are the market item's."""
    capture, market_open = data.get("capture"), bool(data.get("market_open"))
    if capture == DOWN:
        return _item("data", ACT if market_open else WATCH, f"Capture down: {data.get('capture_reason')}",
                     glance="Capture down")
    if capture == GAP:
        return _item("data", WATCH, f"Capture gap: {data.get('capture_reason')}", glance="Capture gap")
    if capture == RESTING:
        return _item("data", INFO, "Capture resting until the morning start", glance="Resting")
    return _item("data", INFO, "Data fresh" if market_open else "Market closed: the last session's data",
                 glance="Fresh" if market_open else "Last session's")


def market_item(card: dict | None, source: dict | None, collection: dict | None, market_open: bool) -> dict[str, Any]:
    """Market data: the market-data service card (not answering = act now) and the data age it serves (system status
    ``data``: the newest NIFTY context, from Kite bars through market-data). While the market trades, older than its
    limit or not reported = late (act now); a data-collection gap (the view's level ``act``) makes it watch.
    T-4042: ``market_trading`` is the index's own segment; while only F&O trades (``fo_trading``: the stocks' closing
    auction) the F&O stream's newest update is judged by the same limit and the words name each segment's state."""
    if not card:
        return _item("market", WATCH, "Not on the board: the market data service is not on the operations board",
                     glance="Not on board")
    src = source or {}
    age, budget = _num(src.get("nifty_context_age_seconds")), _num(src.get("budget_seconds"))
    age_text = "the last update time is not reported" if age is None else f"last update {_duration(age)} ago"
    age_glance = "age unknown" if age is None else _short_age(age)
    view = collection or {}
    gap = f" · data collection: {view.get('headline') or 'a dataset needs a look'}" \
        if view.get("level") in ("act", "check") else ""
    if card.get("resting"):
        return _item("market", INFO, "Resting overnight: it starts with the morning start", glance="Resting")
    if card.get("starting"):   # T-2521: not answering inside the board's start window after a restart
        return _item("market", WATCH, f"Starting after a restart ({age_text}){gap}", glance="Starting")
    if card.get("health") in ("FAULT", "UNAVAILABLE"):
        return _item("market", ACT, f"Not answering ({age_text}){gap}", glance="Not answering")
    trading = src.get("market_trading") if isinstance(src.get("market_trading"), bool) else market_open
    level = WATCH if view.get("level") == "act" else INFO
    if not trading and src.get("fo_trading") is True:
        # T-4042: the index (and the stocks it is made of) stopped at its own close, F&O trades on: the index feed is
        # not late; the F&O feed is judged by the same limit, on the collector stream's newest update
        segs = f" · {src['segments']}" if src.get("segments") else ""
        fo = _num((view.get("stream") or {}).get("last_update_age_s"))
        fo_text = "F&O stream: the last update time is not reported" if fo is None \
            else f"F&O stream: last update {_duration(fo)} ago"
        if fo is None or (budget is not None and fo > budget):
            within = f", it should be within {_duration(budget)}" if budget is not None else ""
            return _item("market", ACT, f"Late: {fo_text}{within}{segs}{gap}",
                         glance=f"F&O late · {'age unknown' if fo is None else _short_age(fo)}")
        return _item("market", level, f"{fo_text}; the index stopped at its close{segs}{gap}",
                     glance="Collection gap" if gap else f"F&O live · {_short_age(fo)}")
    if trading:
        if age is None or (budget is not None and age > budget):
            within = f", it should be within {_duration(budget)}" if budget is not None else ""
            return _item("market", ACT, f"Late: {age_text}{within}{gap}", glance=f"Late · {age_glance}")
        return _item("market", level, f"Live: {age_text}{gap}", glance="Collection gap" if gap else f"Live · {age_glance}")
    return _item("market", level, f"Market closed: {age_text}; nothing new until the next session{gap}",
                 glance="Collection gap" if gap else f"Closed · {age_glance}")


def cash_item(cash: dict | None, now: datetime, *, machine: str | None = None,
              error: str | None = None) -> dict[str, Any]:
    """Start-of-day cash read (capital_snapshot.first_read): fine once the first margins read at or after the pre-open is
    stored; waiting before the pre-open; otherwise act now (no lots on idea cards). Says only WHETHER and WHEN it was
    read: the figure is the Desk Size card's (design 8.1). An unverified day has no pre-open: fails closed."""
    import shared.session
    if machine == DEV:
        return _item("cash", INFO, "Dev PC: no Kite login, so no start-of-day cash read, by design", glance="Dev PC")
    if cash is None:
        return _item("cash", WATCH, f"Cash read not checked ({error or 'no answer'})", glance="Not checked")
    today = now.astimezone(shared.session.IST).date().isoformat()
    if cash.get("read_at"):
        on = "" if cash.get("day") in (None, today) else f" on {_day(cash['day'])} (the last session)"
        weekday = "" if cash.get("day") in (None, today) else f" {_day(cash['day']).split(' ')[0]}"
        return _item("cash", INFO, f"First margins read {_clock(cash['read_at'])}{on}",
                     glance=f"Read {_clock(cash['read_at'])}{weekday}")
    if cash.get("trading_day") is False:
        return _item("cash", INFO, "No session today: no cash read is due (no earlier read stored)", glance="Not due")
    preopen = cash.get("preopen")
    local = now.astimezone(shared.session.IST)
    if cash.get("trading_day") is True and preopen and local.hour * 60 + local.minute < (_minutes(preopen) or 0):
        return _item("cash", INFO, f"Waits for the first margins read at or after {preopen}", glance=f"Due {preopen}")
    return _item("cash", ACT, "Not read yet today: Kite cash and lots not available on idea cards", glance="Not read")


def services_item(cards: list[dict]) -> dict[str, Any]:
    """The service cards (the AI card and a collector that rests on purpose are not 'down'; T-2521: a service starting
    after a restart, inside the board's start window, is watched, not down)."""
    judged = [c for c in cards if c.get("id") not in ("ai", "jobs") and not c.get("resting")]
    down = [c.get("label") or c.get("id") for c in judged if c.get("health") == "FAULT"]
    starting = [c.get("label") or c.get("id") for c in judged if c.get("starting")]
    warn = [c.get("label") or c.get("id") for c in judged if c.get("health") == "WARN"]
    if down:
        return _item("services", ACT, "Down: " + ", ".join(down) + (f"; starting: {', '.join(starting)}"
                                                                     if starting else ""), glance=f"{len(down)} down")
    if starting:
        return _item("services", WATCH, "Starting after a restart: " + ", ".join(starting),
                     glance=f"{len(starting)} starting")
    if warn:
        return _item("services", WATCH, "Needs a look: " + ", ".join(warn), glance=f"{len(warn)} to check")
    return _item("services", INFO, "All services answering", glance="All up")


def machine_item(watchdog: dict | None) -> dict[str, Any]:
    """T-3202 (owner 7 Nov 2026: the PC at 80-90 % memory and heating): the host watchdog's machine memory read
    (status.json machine_memory: Windows RAM and the WSL VM against deploy/ops.conf JOBS_HEAVY_WINDOWS_RAM_MAX_PCT,
    WINDOWS_FREE_FLOOR_MB and VM_FREE_HOLD_MB), its words as written. High is a watch row (test runs wait by
    themselves); never a gate."""
    m = (watchdog or {}).get("machine_memory")
    if not isinstance(m, dict) or not isinstance(m.get("line"), str):
        return _item("machine", INFO, "Machine memory: not measured (the host watchdog has not reported it)",
                     glance="Not measured")
    if m.get("level") == "high":
        # T-3809: the row that says why pages and services can answer slowly while the PC is short of memory (the Overall
        # tile names the slow parts; this names a cause that is not theirs to fix)
        return _item("machine", WATCH, f"{m['line']} Pages and services can answer slower while it stays high.", glance="Memory high")
    if m.get("level") == "ok":
        return _item("machine", INFO, m["line"], glance="Fine")
    return _item("machine", INFO, m["line"], glance="Not measured")


def jobs_item(cards: list[dict]) -> dict[str, Any]:
    card = next((c for c in cards if c.get("id") == "jobs"), None) or {}
    if card.get("health") == "WARN":
        # T-3468: a job whose latest run failed, or only an earlier run in the last 24 h (the latest ran again)
        glance = "A job failed" if card.get("jobs_state") == "FAILED" or not card.get("jobs_state") else "A run failed"
        return _item("jobs", WATCH, card.get("message") or "A nightly job failed", glance=glance)
    if card.get("health") in (None, "UNAVAILABLE"):
        return _item("jobs", WATCH, card.get("message") or "Nightly job state not known", glance="Not known")
    return _item("jobs", INFO, "Nightly jobs fine", glance="Fine")


_LAST_WRITE = re.compile(r"Last write (\d+) s ago")
_REC_STARTS = re.compile(r"\(starts (\d{1,2}:\d{2}) IST\)")
# the short state of each broker recorder answer (broker session_controller._recorder_check), by its opening words
_REC_GLANCE = (("No session today", "Not expected"), ("Trading day not verified", "Not judged"),
               ("No session schedule", "Not judged"), ("No recording for today", "Not started"),
               ("Stopped as scheduled", "Stopped on time"), ("Last poll", "Recording"), ("Last write", "Recording"),
               ("No new event", "Quiet"))


def recorder_item(today: dict | None, now: datetime, error: str | None = None) -> dict[str, Any]:
    """The session recorder: the broker's own "Session recorder" check (GET /session/today, broker
    session_controller._recorder_check, timed by shared.session: PASS / FAIL / UNKNOWN). FAIL = act now (no timing
    evidence for the evening review); PASS and UNKNOWN (before its start, a quiet log) are information."""
    if today is None:
        return _item("rec", WATCH, f"Session recorder not checked ({error or 'no answer'})", glance="Not checked")
    check = next((c for c in today.get("checks") or [] if isinstance(c, dict) and c.get("name") == "Session recorder"),
                 None)
    if check is None:
        return _item("rec", INFO, "Session recorder not reported", glance="Not reported")
    detail = str(check.get("detail") or "not reported")
    ago = _LAST_WRITE.search(detail)
    if ago:
        detail = detail.replace(ago.group(0), f"Last write at {_clock(now - timedelta(seconds=int(ago.group(1))), True)}")
    if check.get("status") == "FAIL":
        return _item("rec", ACT, f"Stopped: {detail} · no timing evidence for the evening review; nothing else is "
                                 "affected", glance="Stopped")
    glance = next((short for head, short in _REC_GLANCE if detail.startswith(head)), "Reported")
    # T-3809 (System page 17 Nov before the open: "Session recorder: Not started", read as a fault): before its start
    # the glance says when it starts (the broker's own words carry the time)
    starts = _REC_STARTS.search(detail) if detail.startswith("No recording for today") else None
    if starts:
        glance = f"Starts {starts.group(1)}"
    return _item("rec", INFO, detail, glance=glance)


def readiness(items: list[dict]) -> dict[str, Any]:
    """The one verdict: READY unless an item needs fixing; ``worst`` = the first act item, else the first watch item."""
    fix = [i for i in items if i["level"] == ACT]
    watch = [i for i in items if i["level"] == WATCH]
    worst = (fix or watch or [None])[0]
    return {"state": FIX if fix else READY, "count": len(fix), "watch_count": len(watch),
            "worst": {k: worst[k] for k in ("id", "words", "fix_href")} if worst else None, "items": items}


# ── header.data ───────────────────────────────────────────────────────────────────────────────────────────────────────
def data_freshness(*, cards: list[dict], rest: dict | None, collection: dict | None, collection_error: str | None,
                   market_open: bool, budget_seconds: float | None, now: datetime,
                   budget_error: str | None = None) -> dict[str, Any]:
    """{prices_age_seconds, budget_seconds, capture, capture_reason, as_of, market_open} (see the module text).
    T-2520: an unread quote stale limit (``budget_seconds`` None, ``budget_error`` says why) is a gap while the market
    trades, never fresh. T-2521: a collector / market-data card starting after a restart is a gap, not down."""
    by_id = {c.get("id"): c for c in cards}
    view = collection or {}
    ticks = view.get("ticks") or {}
    age = _num(ticks.get("last_tick_age_s"))
    out = {"prices_age_seconds": round(age, 1) if age is not None else None, "budget_seconds": budget_seconds,
           "capture": OK, "capture_reason": None, "as_of": view.get("computed_at") or now.isoformat(),
           "market_open": market_open}
    collector, market = by_id.get("collector") or {}, by_id.get("market-data") or {}
    if collector.get("resting") or (rest or {}).get("collector"):
        out.update(capture=RESTING, capture_reason="the collector rests after the day's work; the morning start "
                                                   "starts it again")
        return out
    down = [c.get("label") or c.get("id") for c in (collector, market)
            if c and not c.get("starting") and c.get("health") in ("FAULT", "UNAVAILABLE")]
    if down:
        out.update(capture=DOWN, capture_reason="not answering: " + ", ".join(down))
        return out
    reasons = [f"{c.get('label') or c.get('id')} starting after a restart" for c in (collector, market)
               if c.get("starting")]
    if market_open and budget_seconds is None:
        reasons.append(f"quote stale limit not read ({budget_error or 'not configured'})")
    if market_open and age is not None and budget_seconds and age > budget_seconds:
        reasons.append(f"newest tick {age:.0f} s old (limit {budget_seconds:.0f} s)")
    if market_open and ticks.get("state") == "unavailable":
        reasons.append(ticks.get("text") or "tick counts not reported")
    for row in view.get("datasets") or []:
        if row.get("id") in LIVE_DATASETS and (row.get("gaps") or row.get("tone") == "act"):
            reasons.append(f"{row.get('label')}: {row.get('text') or row.get('word')}")
    if collection is None:
        reasons.append(f"data collection not read ({collection_error or 'no answer'})")
    if reasons:
        out.update(capture=GAP, capture_reason="; ".join(reasons))
    return out


def build(*, status: dict, cards: list[dict], rest: dict | None, collection: dict | None,
          collection_error: str | None, ban: dict | None, ban_error: str | None, schedule: Any, now: datetime,
          budget_seconds: float | None, budget_error: str | None = None, machine: str | None = None, cash: dict | None = None,
          cash_error: str | None = "not wired", recorder: dict | None = None, recorder_error: str | None = "not wired",
          contracts: dict | None = None, contracts_error: str | None = "not wired",
          facts: dict | None = None) -> dict[str, Any]:
    """{"readiness": ..., "data": ...} for the board header (the board passes what it already read). ``facts`` =
    config_context's facts (ban slots, evening cutoff, misToday, plan exit, minimum days to expiry)."""
    import shared.session
    sources = status.get("sources") or {}
    market_open = bool(status.get("market_open"))
    f = facts or {}
    data = data_freshness(cards=cards, rest=rest, collection=collection, collection_error=collection_error,
                          market_open=market_open, budget_seconds=budget_seconds, now=now, budget_error=budget_error)
    today: date = now.astimezone(shared.session.IST).date()
    try:
        day_state, coverage = schedule.day_state(today), schedule.coverage(today)
    except Exception:  # noqa: BLE001 - an unreadable schedule is an unverified day (fails closed)
        day_state, coverage = None, None
    detail, after = None, None
    try:
        if day_state == "OPEN":
            detail = calendar_detail(today, schedule, contracts, contracts_error, f)
        elif day_state in ("WEEKEND", "HOLIDAY"):
            after = shared.session.next_session(today, schedule=schedule)
    except Exception:  # noqa: BLE001 - the detail is information; the verdict stays the calendar's own
        detail = {"lines": [f"calendar detail {NOT_AVAILABLE}"], "expiring": []}
    by_id = {c.get("id"): c for c in cards}
    items = [kite_item(sources.get("kite"), now, machine),
             ban_item(ban, ban_error, now=now, slots=f.get("banSlots"), cutoff=f.get("banEveningCutoff")),
             calendar_item(day_state, coverage, detail=detail, next_session=after),
             data_item(data),
             market_item(by_id.get("market-data"), sources.get("data"), collection, market_open),
             cash_item(cash, now, machine=machine, error=cash_error),
             services_item(cards), jobs_item(cards),
             recorder_item(recorder, now, recorder_error), machine_item(sources.get("watchdog"))]
    return {"readiness": readiness(items), "data": data}
