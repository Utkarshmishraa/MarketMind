"""T-3611 step 6 (owner 14 Nov 2026, market intelligence): the event risk of one multi-leg strategy, in plain words.

INFORMATION ONLY: nothing here gates, blocks, sizes, approves or orders, and no line says a strategy gains from an event
(a modelled number is a number, never a verdict). Pure over its inputs, shared by the held strategies (trades workbench)
and the Desk strategy ideas (ideas strategy_ideas): the event inputs come from ideas (``event_risk_read.inputs``, served
as GET /api/ideas/event-risk), the scenario numbers from the one strategy math engine (strategy_math.stress gaps).

Four kinds of event context, each kept apart:
* SCHEDULED: calendar events from now to the nearest expiry (the official calendar, the market_events downloads:
  RBI, FOMC, MoSPI, BLS, BEA, EIA, results), each with a scenario line: the modelled change for a gap of the measured
  size on past same-type events (when enough were measured) or the house size (``event_risk.scenario_gap_pct``,
  UNCALIBRATED), up and down.
* BREAKING: news events linked to the underlying first seen since entry (the AI news store, known before now), each
  said official or reported (not confirmed).
* HISTORICAL: how this underlying moved on past same-type events, from stored day bars (gap at the reacting session's
  open and its range, against the close before), with the sample size; empty when nothing was measured.
* MARKET-CONFIRMED: for an event since entry, how far the underlying has already moved since the close before it and
  the at-the-money IV before it against the IV now, when both figures are present.
"""
from __future__ import annotations

from datetime import date, datetime, time
from statistics import median
from typing import Any, Callable

from shared.contracts import strategy_math as sm
from shared.contracts.kite_names import index_spot_name
from shared.contracts.money import rupees
from shared.session import IST

CONTRACT = "event_risk_inputs/1"
HOUSE = "house size"   # the basis words of a gap that was not measured (event_risk.scenario_gap_pct, UNCALIBRATED)
NOTE = ("Gap numbers are modelled (one session of decay included); a house size is not measured. Information only: "
        "never a block and never a reason to hold or exit.")


# ── what kind of event (past and coming events of one kind are compared) ──────────────────────────────────────────────
def event_key(event: dict) -> str:
    """The release id (IN_RBI_MPC, US_FOMC, US_CPI, ...) or the kind; a company's results are per company."""
    if event.get("release"):
        return str(event["release"])
    kind = str(event.get("kind") or "OTHER").upper()
    if kind in ("RBI_POLICY", "RBI_MPC_DECISION"):
        return "IN_RBI_MPC"
    if kind in ("RESULTS", "BOARD_MEETING") and event.get("symbol"):
        return f"RESULTS:{str(event['symbol']).upper()}"
    return kind if kind != "OTHER" else f"OTHER:{short_name(event)}"


# ── which events move a name (T-4219) ────────────────────────────────────────────────────────────────────────────────
# A calendar release that is about ONE industry is listed only for names of that industry; every other release (RBI,
# FOMC, CPI, GDP, a company's own results) is listed for every name as before. UNVALIDATED scope: the EIA's own page
# defines the Weekly Petroleum Status Report as crude oil, gasoline, distillate and other petroleum stocks, supply and
# demand (https://www.eia.gov/petroleum/supply/weekly/, the release the event store schedules); that it moves oil and gas
# names and not a bank is the economics of that content, not a measured move (the ideas read's own history: a median
# gap of 0.03 % on BAJAJFINSV, n 2). Never hides on doubt: a name whose industry is not known keeps every event.
INDUSTRY_RELEASES = {"US_EIA_WPSR": "Oil Gas & Consumable Fuels"}
FINANCIAL_INDEXES = ("NIFTY BANK", "NIFTY FIN SERVICE", "BANKEX")   # spot names (kite_names): every member is Financial Services


def _industry_key(value: Any) -> str:
    return "".join(ch for ch in str(value or "").lower() if ch.isalnum())


def moves_name(event: dict, root: str | None, industry: str | None = None) -> bool:
    """Does this scheduled ``event`` move ``root`` (an underlying, ``industry`` its NSE industry when known)? The ONE rule
    of the Portfolio risk event list and the carry check (both read ``scope_inputs``)."""
    scope = INDUSTRY_RELEASES.get(event_key(event))
    mine = industry or ("Financial Services" if index_spot_name(root) in FINANCIAL_INDEXES else None)
    return scope is None or not mine or _industry_key(scope) == _industry_key(mine)


def scope_inputs(body: dict, industry_of: Callable[[str], str | None]) -> dict:
    """The event_risk_inputs ``body`` with each name's scheduled events cut to the ones that move it (``moves_name``)."""
    symbols = {}
    for root, entry in (body.get("symbols") or {}).items():
        scheduled = entry.get("scheduled") if isinstance(entry, dict) else None
        if not scheduled or not any(event_key(e) in INDUSTRY_RELEASES for e in scheduled):
            symbols[root] = entry   # nothing industry-scoped to decide: no industry is asked
            continue
        mine = industry_of(root)
        symbols[root] = {**entry, "scheduled": [e for e in scheduled if moves_name(e, root, mine)]}
    return {**body, "symbols": symbols}


def short_name(event: dict) -> str:
    """'US CPI release (BLS) (Consumer Price Index ...)' -> 'US CPI release'."""
    label = str(event.get("label") or event.get("title") or event.get("kind") or "event")
    return label.split(" (")[0].split(":")[0].strip() or "event"


def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.astimezone(IST).date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def hm(value: Any) -> time | None:
    try:
        return time.fromisoformat(str(value)[:5]) if value else None
    except ValueError:
        return None


def moment(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
    except ValueError:
        return None
    return moment if moment is None or moment.tzinfo else moment.replace(tzinfo=IST)


# ── HISTORICAL: the underlying's move on past same-type events (stored day bars) ─────────────────────────────────────
def reaction(sessions: list[date], day: date, at: time | None, close: time | None) -> tuple[int | None, list[int], str]:
    """(index of the close before, indexes of the reacting sessions, basis words) in ``sessions`` (sorted days with a
    bar). Known time before the close of a session day: that session; known time after the close or a closed day: the
    next session; time not stored: the event day and the next session (both said)."""
    after = [i for i, s in enumerate(sessions) if s > day]
    same = next((i for i, s in enumerate(sessions) if s == day), None)
    if same is not None and at is not None and close is not None and at < close:
        window, basis = [same], "the event's own session"
    elif same is not None and at is None:
        window, basis = [same] + after[:1], "the event day and the next session (release time not stored)"
    else:
        window, basis = after[:1], "the first session after the release"
    if not window or window[0] == 0:
        return None, [], basis
    return window[0] - 1, window, basis


def past_moves(bars: list[dict], events: list[dict], *, close_of: Callable[[date], time | None]) -> list[dict]:
    """One row per past event with day bars around it: gap (%) at the reacting session's open, range (%) of the
    reacting sessions and the close-to-close move (%), all against the close before. ``bars``: [{session, open, high,
    low, close}] sorted by session."""
    sessions = [_day(b["session"]) for b in bars]
    out = []
    for event in events:
        day = _day(event.get("date"))
        if day is None:
            continue
        prev, window, basis = reaction(sessions, day, hm(event.get("time")), close_of(day))
        if prev is None or not bars[prev]["close"]:
            continue
        base = float(bars[prev]["close"])
        rows = [bars[i] for i in window]
        out.append({"date": day.isoformat(), "basis": basis,
                    "gap_pct": round((float(rows[0]["open"]) / base - 1) * 100, 2),
                    "range_pct": round((max(float(r["high"]) for r in rows) - min(float(r["low"]) for r in rows))
                                       / base * 100, 2),
                    "move_pct": round((float(rows[-1]["close"]) / base - 1) * 100, 2)})
    return out


def summary(rows: list[dict]) -> dict:
    """{n, median_abs_gap_pct, max_abs_gap_pct, median_range_pct} of measured rows; n = 0: not measured."""
    if not rows:
        return {"n": 0}
    gaps = [abs(r["gap_pct"]) for r in rows]
    return {"n": len(rows), "median_abs_gap_pct": round(median(gaps), 2), "max_abs_gap_pct": round(max(gaps), 2),
            "median_range_pct": round(median(r["range_pct"] for r in rows), 2), "dates": [r["date"] for r in rows]}


# ── the scenario numbers (strategy_math.stress, one gap up and down) ──────────────────────────────────────────────────
def gap_size(measured: dict | None, cfg: dict) -> tuple[float, str]:
    """(gap %, basis words): the measured median gap when at least ``min_sample`` events were measured, else the house
    size (UNCALIBRATED)."""
    n = int((measured or {}).get("n") or 0)
    if n >= int(cfg["min_sample"]) and (measured or {}).get("median_abs_gap_pct"):
        return float(measured["median_abs_gap_pct"]), f"median of {n} past"
    return float(cfg["scenario_gap_pct"]), HOUSE


def scenario(legs: list, quote, now: datetime, *, index: bool | None, gap_pct: float, schedule=None,
             cfg: dict | None = None) -> dict:
    """{up, down} rupee change of the strategy's model value for a gap of ``gap_pct`` after one session of decay, or
    {unavailable: reason}."""
    try:
        out = sm.stress(legs, quote, now, index=index, moves_pct=[], iv_shifts_points=[], gaps_pct=[gap_pct, -gap_pct],
                        schedule=schedule, cfg=cfg)
    except ValueError as exc:
        return {"unavailable": str(exc)}
    if out.get("unavailable"):
        return {"unavailable": "; ".join(out["unavailable"].values())}
    by = {g["gap_pct"]: g["change"] for g in out["gaps"]}
    return {"up": by.get(gap_pct), "down": by.get(-gap_pct), "quality": out["quality"]}


def _scenario_words(sc: dict, gap: float, basis: str, what: str) -> str:
    if "unavailable" in sc:
        return f"scenario not modelled ({sc['unavailable']})"
    return (f"a {gap:g}% gap = {rupees(sc['down'], signed=True)} down, {rupees(sc['up'], signed=True)} up "
            f"on this {what} ({basis})")


def near_atm_iv(marked: dict | None) -> float | None:
    """The IV (percent) of the option leg whose strike is nearest the underlying price in a strategy_math.mark answer
    (MARKET-CONFIRMED compares it with the at-the-money IV recorded before an event); None when not solved."""
    spot = ((marked or {}).get("underlying") or {}).get("price")
    rows = [r for r in (marked or {}).get("legs") or [] if r.get("iv") and r.get("strike") is not None]
    if not spot or not rows:
        return None
    return round(min(rows, key=lambda r: abs(float(r["strike"]) - float(spot)))["iv"] * 100, 2)


# ── the context of one strategy ───────────────────────────────────────────────────────────────────────────────────────
def _empty(reason: str) -> dict:
    return {"information_only": True, "state": "unavailable", "reason": reason, "scheduled": [], "breaking": [],
            "historical": [], "market_confirmed": [], "lines": [], "note": NOTE}


def context(*, what: str, underlying: str, legs: list, quote, now: datetime, index: bool | None, entry_at: datetime | None,
            expiry: date | None, inputs: dict | None, cfg: dict, schedule=None, iv_now: float | None = None) -> dict:
    """The event context of one strategy (``what``: its plain name, 'iron condor'). ``inputs``: this underlying's
    entry of the event_risk_inputs read (None or a state other than OK: said unavailable, never 'no event').
    ``iv_now``: the at-the-money IV now (percent), for MARKET-CONFIRMED."""
    if not inputs or inputs.get("state") not in ("OK", "PARTIAL"):
        return _empty((inputs or {}).get("reason") or "the event read was not available")
    ev_cfg, today = cfg["event_risk"], now.astimezone(IST).date()
    entry = entry_at or now
    history = inputs.get("history") or {}
    out = {"information_only": True, "state": "ok", "reason": None, "scheduled": [], "breaking": [], "historical": [],
           "market_confirmed": [], "lines": [], "note": NOTE, "unread": list(inputs.get("unread") or []),
           "expiry": expiry.isoformat() if expiry else None}
    spot = getattr(quote, "price", None)
    memo: dict[float, dict] = {}

    def sc(gap: float) -> dict:
        if gap not in memo:
            memo[gap] = scenario(legs, quote, now, index=index, gap_pct=gap, schedule=schedule, cfg=cfg)
        return memo[gap]

    for e in inputs.get("scheduled") or []:
        day = _day(e.get("date"))
        if day is None or day < today or (expiry is not None and day > expiry):
            continue
        key = e.get("key") or event_key(e)
        gap, basis = gap_size(history.get(key), ev_cfg)
        result = sc(gap)
        line = f"{short_name(e)} {day:%d %b}: " + _scenario_words(result, gap, basis, what)
        out["scheduled"].append({**e, "key": key, "gap_pct": gap, "gap_basis": basis, "scenario": result, "line": line})
    for key in dict.fromkeys(s["key"] for s in out["scheduled"]):
        got = history.get(key) or {}
        if int(got.get("n") or 0) <= 0:
            continue
        name = next(short_name(s) for s in out["scheduled"] if s["key"] == key)
        few = " (too few to rely on)" if got["n"] < int(ev_cfg["min_sample"]) else ""
        out["historical"].append({"key": key, **got, "line": (
            f"Past {name} days on {underlying}: median gap {got['median_abs_gap_pct']:g}%, largest "
            f"{got['max_abs_gap_pct']:g}%, median range {got['median_range_pct']:g}% ({got['n']} events){few}")})
    news = inputs.get("news") or {}
    for n in news.get("events") or []:
        seen = moment(n.get("first_seen_at"))
        if seen is None or seen < entry or seen > now:
            continue
        word = "Official" if n.get("official") else "Reported, not confirmed"
        out["breaking"].append({**n, "line": f"{word}: {str(n.get('title') or 'a linked report')[:70]} "
                                             f"(seen {seen.astimezone(IST):%d %b %H:%M})"})
    if out["breaking"]:
        gap, basis = float(ev_cfg["scenario_gap_pct"]), HOUSE
        out["breaking_scenario"] = {"gap_pct": gap, "scenario": sc(gap),
                                    "line": "If this news moves it, " + _scenario_words(sc(gap), gap, basis, what)}
    elif news.get("state") not in (None, "OK"):
        out["unread"].append(f"news: {news.get('reason') or news.get('state')}")
    happened = [*({**e, "_at": moment(e.get("at")) or datetime.combine(_day(e["date"]), time(0), IST),
                   "_untimed": not e.get("at")} for e in inputs.get("happened") or [] if _day(e.get("date"))),
                *({**n, "_at": moment(n.get("first_seen_at")), "_untimed": False}
                  for n in news.get("events") or [] if moment(n.get("first_seen_at")))]
    for e in happened:   # a dated event without its release time counts by its day
        since_entry = e["_at"].date() >= entry.astimezone(IST).date() if e["_untimed"] else e["_at"] >= entry
        if not since_entry or e["_at"] > now or not e.get("close_before") or not spot:
            continue
        move = round((float(spot) / float(e["close_before"]) - 1) * 100, 2)
        iv_before = e.get("atm_iv_before")
        iv = (f", ATM IV {iv_before:.1f}% before, {iv_now:.1f}% now" if iv_before and iv_now
              else ", IV before it not recorded")
        name = short_name(e) if e.get("kind") else str(e.get("title") or "the report")[:40]
        out["market_confirmed"].append({"name": name, "move_pct": move, "atm_iv_before": iv_before, "iv_now": iv_now,
                                        "line": f"Since {name} ({e['_at'].astimezone(IST):%d %b}): {underlying} moved "
                                                f"{move:+.2f}%{iv}"})
    limit = int(ev_cfg["max_lines"])
    out["lines"] = ([s["line"] for s in out["scheduled"]][:limit] + [h["line"] for h in out["historical"]][:limit]
                    + [b["line"] for b in out["breaking"]][:limit]
                    + ([out["breaking_scenario"]["line"]] if out.get("breaking_scenario") else [])
                    + [m["line"] for m in out["market_confirmed"]][:limit])
    if not out["scheduled"] and expiry is not None:
        out["lines"].insert(0, f"No scheduled event in the sources read before the {expiry:%d %b} expiry"
                            + (" (some sources were not read)" if out["unread"] else ""))
    return out
