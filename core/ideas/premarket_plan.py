"""T-337: "Today's game plan" - the pre-market routine in one read model. Everything here is assembled from data the Orchestrator
ALREADY holds (market-context, the picks board, the scanner via the engine loopback, the stored regime, risk.yaml, the risk
budget, the ban list, the event calendar, last session's outcomes); this module never calls Kite and invents no rule.
`build_plan` is pure (fixtures in, plan out); `PremarketPlanService` only gathers the inputs, each guarded so a missing source
becomes null + a reason, never an error. Decision support - not orders. Contract: docs/designs/T-337-premarket-plan.md."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import shared.session
from shared.contracts.kite_names import INDEX_DAILY_KEYS, INDEX_SPOT_NAMES
from shared.contracts.money import rupees
from ideas.ideas.lifecycle import HOLD_UNTIL, holds_overnight
from ideas.regime_vocab import no_trend_reason, to_canonical
from ideas import clock as clk
from ideas.clock import ist_hhmm
from ideas.ideas.index_plan import INDEX_PLAN_SYMBOL, MIN_OPENING_BARS, PLAN_AT, index_plan_event_id   # T-1528: defined once
from ideas.session import IST

_log = logging.getLogger(__name__)
SCHEMA = "premarket_plan/1"
LABEL = "Decision support - not orders"
INDICES = ("NIFTY", "BANKNIFTY")
# T-772: the signal engine names indices by their Kite tradingsymbol; the plan looked up "NIFTY" and never matched.
# T-905 / SSOT-02: both maps are projections of the one index-name home (shared.contracts.kite_names).
SCANNER_INDEX_NAMES = {s: INDEX_SPOT_NAMES[s] for s in INDICES}
# T-772 RECURRING: the closed daily candles the ideas store keeps (idea_daily_bars, Kite daily) per index
DAILY_SYMBOLS = {s: INDEX_DAILY_KEYS[s] for s in INDICES}


def previous_session_levels(bars: Any, today: Any) -> dict | None:
    """T-772 RECURRING (live 16-17 Oct): yesterday's high / low / close from the last CLOSED daily candle before
    ``today`` (Kite daily, the same source the chart draws PDH / PDL from). The scanner only holds them after its
    08:45 warm-up on a trading day, so it cannot be the only source of a fact fixed at the previous close."""
    closed = [b for b in (bars or []) if getattr(b, "ts", None) is not None and b.ts.date() < today]
    if not closed:
        return None
    b = closed[-1]
    return {"pdh": _num(b.high), "pdl": _num(b.low), "pdc": _num(b.close), "session": b.ts.date().isoformat()}
VERIFY_DIR_ENV = "MARKETMIND_VERIFY_DIR"
VERIFY_DIR_DEFAULT = "/var/log/marketmind/verify"
_GO_FILE = re.compile(r"^go-no-go-(\d{8})-(\d{6})\.md$")


# T-774: the market-context reason in words (Insight answering TOKEN_EXPIRED is a Kite login problem, not Insight down).
CONTEXT_REASONS = {"INSIGHT_UNREACHABLE": "Insight data service not answering",
                   "KITE_SESSION_EXPIRED": "the Kite session has expired (Insight answered TOKEN_EXPIRED); log in to Kite again",
                   "NO_OPTION_DATA": "no option data for this symbol",
                   "CHAIN_NOT_SERVED": "option chain not built for this symbol (market-data builds index chains only)",
                   "NOT_READ_YET": "not read yet (the first read is running; the next plan has it)"}   # T-1648

def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf") else None


def _fmt(v: Any) -> str:
    n = _num(v)
    return "?" if n is None else (f"{n:,.0f}" if abs(n) >= 1000 and n == int(n) else f"{n:,.2f}".rstrip("0").rstrip("."))


def _reasoned(values: dict, defaults: dict[str, str]) -> dict:
    """Attach `reasons`: one sentence for every null value (the caller's default reason unless it already set one)."""
    reasons = dict(values.pop("reasons", {}) or {})
    for key, why in defaults.items():
        if values.get(key) is None and key not in reasons:
            reasons[key] = why
    values["reasons"] = {k: v for k, v in reasons.items() if values.get(k) is None}
    return values


# -- (a) backdrop ----------------------------------------------------------------------------------------------------------
def closed_session(now: datetime, schedule: Any = None) -> str | None:
    """T-2176: the session (IST date) whose close began the current quiet spell (shared.session.quiet_since), i.e. the
    session that closed option-chain values belong to off-market. None while prices can move or the calendar cannot
    say (fail closed: the level then keeps no as-of)."""
    try:
        since = shared.session.quiet_since(now, schedule)
    except Exception:   # noqa: BLE001 - an unreadable schedule means no as-of, never an error
        return None
    return since.astimezone(IST).date().isoformat() if since is not None else None


def backdrop_index(symbol: str, ctx: Any, scan_ctx: dict | None, prev: dict | None = None,
                   close_session: str | None = None) -> dict:
    # T-1648: the reason of an unavailable context is kept (it was dropped with the context, so every one read
    # "Insight data service not answering", an expired Kite session and a first read still running included)
    ctx_reason = ctx.get("reason") if isinstance(ctx, dict) and not ctx.get("available") else None
    ctx = ctx if isinstance(ctx, dict) and ctx.get("available") else None
    sc = scan_ctx or {}
    prev = prev or {}
    pdc = _num(ctx.get("previous_close")) if ctx else None
    if pdc is None:
        pdc = _num(prev.get("pdc"))
    if pdc is None:
        pdc = _num(sc.get("pdc"))
    # T-772: the closed daily candle first (fixed at the previous close), the scanner's previous session only as fallback
    pdh = _num(prev.get("pdh")) if prev.get("pdh") is not None else _num(sc.get("pdh"))
    pdl = _num(prev.get("pdl")) if prev.get("pdl") is not None else _num(sc.get("pdl"))
    levels_source = (f"Kite daily candle of {prev['session']} (stored)" if any(_num(prev.get(k)) is not None for k in ("pdh", "pdl", "pdc"))
                     else "signal-engine scanner (previous session)" if any(_num(sc.get(k)) is not None for k in ("pdh", "pdl", "pdc")) else None)
    spot = _num(ctx.get("spot")) if ctx else None
    if spot is None:
        spot = _num(sc.get("ltp"))
    pcr = (ctx or {}).get("pcr") if isinstance((ctx or {}).get("pcr"), dict) else None
    walls = (ctx or {}).get("walls") if isinstance((ctx or {}).get("walls"), dict) else {}
    mp = (ctx or {}).get("max_pain") if isinstance((ctx or {}).get("max_pain"), dict) else None
    ctx_source = (ctx or {}).get("source") or "market context"
    ctx_as_of = (ctx or {}).get("as_of")
    # T-2176 (live 29 Oct 07:15: KITE_CLOSED context, as_of null): closed values with no read time are stamped with the
    # session they belong to (the one whose close began the quiet spell); a live context never borrows it
    ctx_session = close_session if ctx and not ctx_as_of and not ctx.get("live") else None
    scanner_stale = bool((scan_ctx or {}).get("stale"))
    out = {
        "symbol": symbol, "spot": spot, "pdc": pdc, "pdh": pdh, "pdl": pdl,
        "levels_source": levels_source, "levels_session": prev.get("session") if prev.get("pdh") is not None else None,
        "pdc_source": ctx_source if ctx and _num(ctx.get("previous_close")) is not None else levels_source or ("signal-engine scanner (previous session)" if _num(sc.get("pdc")) is not None else None),
        "pdc_as_of": (ctx_as_of or ctx_session) if ctx and _num(ctx.get("previous_close")) is not None else prev.get("session") or sc.get("as_of") or sc.get("timestamp"),
        "pdh_source": levels_source, "pdh_as_of": prev.get("session") if prev.get("pdh") is not None else sc.get("as_of") or sc.get("timestamp"),
        "pdl_source": levels_source, "pdl_as_of": prev.get("session") if prev.get("pdl") is not None else sc.get("as_of") or sc.get("timestamp"),
        "spot_vs_pdc_pct": round((spot - pdc) / pdc * 100, 2) if spot is not None and pdc else None,
        "gap_pct": _num(sc.get("gap_pct")),
        "pcr": _num(pcr.get("value")) if pcr else None, "pcr_band": pcr.get("band") if pcr else None,
        "resistance_wall": walls.get("resistance") if isinstance(walls.get("resistance"), dict) else None,
        "support_wall": walls.get("support") if isinstance(walls.get("support"), dict) else None,
        "max_pain": _num(mp.get("strike")) if mp else None,
        "source": (ctx or {}).get("source"), "as_of": (ctx or {}).get("as_of"), "close_session": ctx_session,
        "stale": bool((ctx or {}).get("stale")) if ctx else None,
        "scanner_stale": scanner_stale,
    }
    why = str(ctx_reason or "INSIGHT_UNREACHABLE")
    no_ctx = "market-context unavailable: " + CONTEXT_REASONS.get(why, why)
    return _reasoned(out, {
        "spot": "no live index price held right now",
        "pdc": "previous close not held (no market-context, no stored daily candle and no scanner row)",
        "pdh": "previous-day high not held (no stored closed daily candle and no scanner context row for the index)",
        "pdl": "previous-day low not held (no stored closed daily candle and no scanner context row for the index)",
        "spot_vs_pdc_pct": "needs both a live price and the previous close",
        "gap_pct": "gap needs today's open; the scanner reports it only after the open prints",
        "pcr": no_ctx, "pcr_band": no_ctx, "resistance_wall": no_ctx, "support_wall": no_ctx, "max_pain": no_ctx})


def regime_freshness(as_of: Any, marked_stale: Any, now: datetime) -> tuple[bool, str | None]:
    """T-2818: the ONE freshness rule of the regime reading (the backdrop, the morning brief's bias and the session plan's
    bias all use it). Stale when the snapshot says so or when it was taken before the newest session (today on a trading
    day, the last session on a weekend / holiday: G7 #25, Friday's reading is not stale on Saturday; shared.session)."""
    session_day = shared.session.previous_session(now.astimezone(IST).date(), inclusive=True)
    try:
        day = datetime.fromisoformat(str(as_of).replace("Z", "+00:00")).astimezone(IST).date() if as_of else None
    except ValueError:
        day = None
    if day is not None and day < session_day:
        return True, f"regime snapshot is from {day.isoformat()}, not the session of {session_day.isoformat()}"
    return (True, "regime snapshot marked stale") if marked_stale else (False, None)


def regime_block(snapshot: dict | None, captured_at: str | None, now: datetime) -> dict:
    if not snapshot:
        return {"canonical": None, "native": None, "confidence": None, "as_of": None, "source": "ideas service regime snapshot", "stale": None,
                "reasons": {"canonical": "no regime snapshot stored yet (it is computed during the session)"}}
    c = to_canonical(snapshot.get("regime"), "ORCHESTRATOR_LIVE", captured_at)
    reason = no_trend_reason(c)
    stale, stale_reason = regime_freshness(captured_at, snapshot.get("stale"), now)
    return {"canonical": c["canonical"], "native": c["native"], "confidence": snapshot.get("confidence"), "as_of": captured_at,
            "source": "ideas service regime snapshot", "stale": stale, "stale_reason": stale_reason,
            "vocabulary": c["vocabulary"], "qualifier": c.get("qualifier"),
            "reasons": {"canonical": reason} if reason else {}}


def vix_block(indices: Any) -> dict:
    vix = (indices or {}).get("vix") if isinstance(indices, dict) else None
    status = (indices or {}).get("orchestrator") if isinstance(indices, dict) else None
    value = _num(vix.get("current")) if isinstance(vix, dict) else _num(vix)
    if value is None:
        return {"value": None, "source": None, "as_of": None, "stale": None,
                "reasons": {"value": "India VIX not available from the Insight data service"}}
    return {"value": value, "source": (vix.get("source") if isinstance(vix, dict) else None) or (indices or {}).get("source") or "Insight index snapshot",
            "as_of": ((vix.get("as_of") if isinstance(vix, dict) else None)
                      or (status or {}).get("observed_at") or (indices or {}).get("as_of")),
            "stale": (bool((vix or {}).get("stale")) if isinstance(vix, dict) and "stale" in vix
                      else (status or {}).get("status") == "STALE"), "reasons": {}}


# -- (b) risk budget in words ----------------------------------------------------------------------------------------------
def risk_block(risk: dict | None, budget: dict | None, guard: dict | None = None) -> dict:
    """T-400 / T-882: the account facts in words (Kite start-of-day cash); no 1R or daily budget exists since T-882. The trades-per-day and cooldown guardrails (config/guardrails.yaml, default off) are
    ADVISORY only and shown only when on (D-006). Unknown -> null with a reason, never a number."""
    if guard is None:
        from ideas import guardrails
        guard = guardrails.load()
    on = isinstance(guard, dict) and guard.get("enabled") is True
    g = guard if on else {}
    allowed = g.get("trades_per_day")
    cooldown = _num(g.get("cooldown_after_loss_minutes"))
    b = budget or {}
    equity, one_r, daily = _num(b.get("equity")), _num(b.get("one_r")), _num(b.get("daily_budget_rupees"))
    unavailable = b.get("unavailable") if isinstance(b.get("unavailable"), dict) else {}
    off = "personal guardrails are off (config/guardrails.yaml; ADVISORY only, never a gate)"
    out = {"trades_allowed_per_day": allowed if isinstance(allowed, int) and not isinstance(allowed, bool) else None,
           "max_open_trades": None, "max_consecutive_losses": None, "guardrails_enabled": on,
           "equity": equity, "equity_source": b.get("equity_source") if equity else None,
           "risk_pct": _num(b.get("risk_pct")) if equity else None, "one_r_rupees": one_r,
           "daily_limit_r": _num(b.get("daily_limit_r")), "daily_budget_rupees": daily,
           "risk_pct_confirmed": b.get("confirmed") if b else None,
           "your_setting": b.get("your_setting") if b else None}
    why_base = unavailable.get("base") or "Kite margins not read yet"
    out = _reasoned(out, {
        "trades_allowed_per_day": off, "max_open_trades": "not a rule (D-006)",
        "max_consecutive_losses": "not a rule (D-006)", "equity": why_base, "equity_source": why_base,
        "risk_pct": unavailable.get("risk_pct") or why_base, "one_r_rupees": unavailable.get("one_r") or why_base,
        "daily_limit_r": unavailable.get("daily_limit_r") or "daily_limit_r not set",
        "daily_budget_rupees": unavailable.get("daily_budget_rupees") or why_base,
        "risk_pct_confirmed": "risk budget not available", "your_setting": "risk budget not available"})
    # T-882 (owner 16 Oct: no personal rules): no 1R or daily budget; the plan states the account fact and what cards show
    parts = []
    if equity is not None:
        parts.append(f"Kite start-of-day cash {rupees(equity, unknown='?')}.")
    else:
        parts.append(f"Kite start-of-day cash: UNAVAILABLE ({why_base}).")
    parts.append("No personal risk percent or daily budget: each card shows its rupee loss per lot at the stop (all-in) "
                 "and the lots your Kite cash allows.")
    advisory = []
    if out["trades_allowed_per_day"] is not None:
        advisory.append(f"{out['trades_allowed_per_day']} trades in a day")
    if cooldown is not None:
        advisory.append(f"a new trade within {cooldown:g} min of a loss")
    if advisory:
        parts.append("Advisory guardrails (warn only, never block): " + "; ".join(advisory) + ".")
    out["words"] = " ".join(parts)
    return out


# -- (c) calendar flags ----------------------------------------------------------------------------------------------------
def next_session_after_close(now: datetime, holidays: set[str] | None, schedule: Any = None) -> date | None:
    """T-2509 F6: the session whose events the plan shows once the market is quiet (after the F&O close, a weekend or a
    holiday, and the morning before the pre-open): the first session after the one that closed (shared.session
    quiet_since; Friday evening and all weekend: Monday). None while prices can move or the calendar cannot say."""
    close = closed_session(now, schedule)
    if close is None or holidays is None:
        return None
    return shared.session.next_session(date.fromisoformat(close), holidays, schedule)


EVENTS_LOOKAHEAD_DAYS = 21   # T-2684: calendar days the "next:" words look ahead (display only, not a market rule)


def _event_rows(events: list[dict], day: date) -> list[dict]:
    return [{"kind": e["kind"], "label": e["label"], "symbols": e.get("symbols") or [],
             "source": e.get("source") or "config/event_calendar.yaml", "source_url": e.get("source_url")}
            for e in events if e.get("date") == day]


def no_events_reason(after: date, events: list[dict], store_reason: str | None = None) -> str:
    """T-2684: why a day lists no event, with the next listed one ('no scheduled event today; next: NIFTY weekly
    options expiry Mon 9 Nov'). Says which sources could not be read, so an empty day is never read as 'all clear'."""
    later = [e for e in events if isinstance(e.get("date"), date) and e["date"] > after and e.get("kind") != "HOLIDAY"]
    if later:
        nxt = min(later, key=lambda e: e["date"])
        text = f"next: {nxt['label']} {nxt['date']:%a} {nxt['date'].day} {nxt['date']:%b} ({nxt.get('source') or 'config/event_calendar.yaml'})"
    else:
        text = f"none listed in the next {EVENTS_LOOKAHEAD_DAYS} days"
    if store_reason:
        text += f"; expiries and results not read: {store_reason}"
    return text


def calendar_block(today: date, events: list[dict], banned: list[str] | None, ban_note: str | None,
                   holidays: set[str] | None, ban_label: str | None = None, next_session: date | None = None,
                   store_reason: str | None = None) -> dict:
    """``events``: ``event_check.day_events`` rows (official calendar, market event downloads, exchange calendar)
    from today on; ``store_reason``: why the market event downloads could not be read (said in the empty-day words)."""
    todays = _event_rows(events, today)
    adjacent = None
    reason = None
    if holidays is None:
        reason = "exchange calendar unreadable"
    else:
        # T-1641: holiday / session answers from the one schedule reader (a served special session such as Muhurat
        # Sun 8 Nov 2026 is a session, never a holiday; a weekend is not a holiday)
        def is_hol(d: date) -> bool:
            return shared.session.is_holiday(d, holidays)
        yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
        flags = []
        if is_hol(today):
            flags.append("Today is an exchange holiday")
        if is_hol(yesterday):
            flags.append("Yesterday was an exchange holiday")
        if is_hol(tomorrow):
            flags.append("Tomorrow is an exchange holiday")
        # a holiday later in the break before the next session (Friday: "Monday is an exchange holiday")
        later, upcoming = tomorrow + timedelta(days=1), shared.session.next_session(today, holidays)
        while later < upcoming:
            if is_hol(later):
                flags.append(f"{later:%A} is an exchange holiday")
            later += timedelta(days=1)
        adjacent = flags
    nexts = _event_rows(events, next_session) if next_session is not None else []
    out = {"events_today": todays,
           "events_reason": f"no scheduled event today; {no_events_reason(today, events, store_reason)}" if not todays else None,
           "fno_ban": banned, "holiday_adjacent": adjacent,
           # user 9 Oct 2026: set when today's list is missing and the previous trading day's list is used
           "fno_ban_label": ban_label if banned is not None else None,
           # T-2509 F6: after the close, at weekends and on holidays the next session's events (null in session)
           "events_next": {"session": next_session.isoformat(), "items": nexts,
                           "reason": None if nexts else f"no scheduled event that session; {no_events_reason(next_session, events, store_reason)}"}
           if next_session is not None else None,
           "events_sources": "official calendar (config/event_calendar.yaml), market event downloads (Kite instrument "
                             "list, NSE event calendar), NSE exchange calendar"}
    out["reasons"] = {k: v for k, v in {"fno_ban": (ban_note or "F&O ban list not available") if banned is None else None, "holiday_adjacent": reason}.items() if v}
    return out


# -- (d) watch plan: trigger text from existing levels only ------------------------------------------------------------------
def pick_triggers(row: dict) -> list[str]:
    lv = row.get("levels") or {}
    entry, stop = _num(lv.get("entry")), _num(lv.get("stop"))
    targets = [t for t in (lv.get("targets") or []) if _num(t) is not None]
    buy = str(row.get("side")).upper() == "BUY"
    if entry is None or stop is None:
        return []
    side_word, away = ("above", "below") if buy else ("below", "above")
    out = [f"If a 5-minute bar closes {side_word} {_fmt(entry)} then the setup has triggered (a brief touch is not enough): stop {_fmt(stop)}"
           + (f", first target {_fmt(targets[0])}." if targets else ".")]
    if targets:
        out.append(f"If price reaches {_fmt(targets[0])} then target 1 is hit: the plan's first take-profit level.")
    out.append(f"If price moves {away} {_fmt(stop)} before the entry then the idea is invalid; if after the entry, the stop is hit.")
    return out


def scan_triggers(row: dict, direction: str) -> list[str]:
    pdh, pdl, pdc = _num(row.get("pdh")), _num(row.get("pdl")), _num(row.get("pdc"))
    out = []
    if direction == "RISING":
        if pdh is not None:
            out.append(f"If a 5-minute bar closes above PDH {_fmt(pdh)} then it is a breakout of yesterday's high (a brief touch is not enough).")
        if pdc is not None:
            out.append(f"If price falls back below PDC {_fmt(pdc)} then the day's gain is gone.")
    else:
        if pdl is not None:
            out.append(f"If a 5-minute bar closes below PDL {_fmt(pdl)} then it is a breakdown of yesterday's low (a brief touch is not enough).")
        if pdc is not None:
            out.append(f"If price recovers above PDC {_fmt(pdc)} then the day's loss is gone.")
    return out


def watch_block(picks: dict | None, scanner: dict | None, banned: list[str] | None, max_scan: int = 5) -> dict:
    p_rows, reasons = [], {}
    if not isinstance(picks, dict):
        reasons["picks"] = "picks board unavailable"
    elif not picks.get("picks"):
        reasons["picks"] = "the picks board has no picks yet (it forms after the daily scan and the 09:30 rescore)"
    for row in ((picks or {}).get("picks") or []):
        lv = row.get("levels") or {}
        p_rows.append({"symbol": row.get("symbol"), "side": row.get("side"), "status": row.get("status"), "rank": row.get("rank"),
                       "entry": _num(lv.get("entry")), "stop": _num(lv.get("stop")), "targets": [t for t in (lv.get("targets") or []) if _num(t) is not None],
                       "rr": _num(lv.get("rr")), "rr_used": lv.get("rr_used"), "tags": list(row.get("tags") or []), "triggers": pick_triggers(row)})
    rising: list[dict] = []
    falling: list[dict] = []
    if not isinstance(scanner, dict) or scanner.get("stale") or scanner.get("engine") == "UNREACHABLE":
        reasons["scanner"] = "scanner unavailable (signal engine not answering or stale); stock lists need live ticks"
    else:
        banned_set = set(banned or [])
        for key, direction, sink in (("rising", "RISING", rising), ("falling", "FALLING", falling)):
            for r in (scanner.get(key) or [])[:max_scan]:
                sink.append({"symbol": r.get("symbol"), "ltp": _num(r.get("ltp")), "change_pct": _num(r.get("change_pct")),
                             "pdc": _num(r.get("pdc")), "pdh": _num(r.get("pdh")), "pdl": _num(r.get("pdl")),
                             "tags": list(r.get("tags") or []), "banned": r.get("symbol") in banned_set,
                             "triggers": scan_triggers(r, direction)})
        if not rising and not falling:
            reasons["scanner"] = "scanner has no ticking stocks yet (it fills once the market is open)"
    return {"picks": p_rows, "rising": rising, "falling": falling, "reasons": reasons}


# -- (e) yesterday ---------------------------------------------------------------------------------------------------------
def recap_block(outcomes: dict | None, session: date | None) -> dict:
    if not isinstance(outcomes, dict) or not isinstance(outcomes.get("summary"), dict):
        return {"session": session.isoformat() if session else None, "counts": None, "total_r": None, "r_known": 0,
                "reasons": {"counts": "last session's outcomes unavailable"}}
    counts = (outcomes["summary"].get("counts") or {})
    rows = [r for r in outcomes.get("items") or [] if r.get("provenance") == "LIVE" and _num(r.get("r_multiple")) is not None]
    total = round(sum(r["r_multiple"] for r in rows), 2) if rows else None
    if not counts.get("triggered"):
        return {"session": outcomes.get("session"), "counts": counts, "total_r": None, "r_known": 0,
                "reasons": {"total_r": "no live ideas triggered on that session"}}
    return {"session": outcomes.get("session"), "counts": counts, "total_r": total, "r_known": len(rows), "win_rate": outcomes["summary"].get("win_rate"),
            "as_of": outcomes.get("as_of"),
            "reasons": {} if total is not None else {"total_r": "no settled trade had a computable R"}}


def _source_level(label: str, value: Any, source: str | None, as_of: str | None, stale: bool = False,
                  reason: str | None = None) -> dict:
    number = _num(value)
    stamp = as_of
    if number is not None and isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp):
        stamp = f"UNAVAILABLE (session date {stamp}; close time not recorded)"
    return {"label": label, "value": number, "text": _fmt(number) if number is not None else None,
            "source": source if number is not None else None, "as_of": stamp if number is not None else None,
            "stale": bool(stale) if number is not None else False,
            "reason": None if number is not None else (reason or f"{label} is not available in the current plan")}


def _staged_params(given: Any) -> dict | None:
    """The staged rule's parameters (config/ideas.yaml, the one source); None when unreadable (the ladder says so)."""
    if isinstance(given, dict):
        return given
    try:
        from ideas.ideas.staged import staged_defaults
        return staged_defaults()
    except Exception:   # noqa: BLE001 - display only: an unreadable rule means no ladder, with its reason
        return None


def nifty_ladder(daily_bars: Any, today: date, plan_row: dict | None, staged: dict | None) -> dict:
    """T-2382 (owner 30 Oct): the NIFTY level ladder both sides, from the ONE rule the 09:30 plan uses
    (ideas.ideas.staged.index_levels: bullish above the previous-day high, bearish below the opening-range low,
    each followed by staged.index_target_atr x daily ATR steps). Today's recorded plan (the INDEX_PLAN row the Desk's
    "Today's plan" strip shows) wins; before it is set, the same rule on the last closed daily candle (no opening bars:
    bearish below the previous-day low). Returns {"above"|"below": {"trigger", "steps"} | None, "reason"}; every level
    keeps its source. Display only: nothing here is a signal or an order."""
    from ideas.ideas.equity import daily_contexts
    from ideas.ideas.staged import index_levels
    # labels only (the values come from index_levels / the plan row); a step without its multiple is "step N"
    multiples = list((staged or {}).get("index_target_atr") or [])

    def steps(values: list, base: str, atr: Any, source: str, as_of: Any, sign: str) -> list[dict]:
        out = []
        for i, v in enumerate(values):
            m = multiples[i] if i < len(multiples) and len(values) == len(multiples) else None
            how = f"{base} {sign} {m:g} x daily ATR {_fmt(atr)}" if m is not None and _num(atr) is not None else f"{base}, step {i + 1}"
            out.append(_source_level(how, v, source, as_of))
        return out

    from ideas.ideas.staged import band_crossed
    p = (plan_row or {}).get("payload") or {}
    crossed = band_crossed(p) if plan_row else None
    if crossed:   # T-2664: today's plan has crossed levels: no ladder from it (and not the rule's guess instead)
        return {"above": None, "below": None, "reason": f"today's NIFTY plan is {crossed}"}
    if plan_row and _num(p.get("bullish_above")) is not None and _num(p.get("bearish_below")) is not None:
        set_at = plan_row.get("event_at")
        source = f"NIFTY plan set {_ist_hhmm(set_at) or '?'} IST (ideas service inbox)"
        return {"above": {"trigger": _source_level("bullish above (today's plan)", p["bullish_above"], source, set_at),
                          "steps": steps([v for v in p.get("upside") or [] if _num(v) is not None], "plan level", p.get("atr"), source, set_at, "+")},
                "below": {"trigger": _source_level("bearish below (today's plan)", p["bearish_below"], source, set_at),
                          "steps": steps([v for v in p.get("downside") or [] if _num(v) is not None], "plan level", p.get("atr"), source, set_at, "-")},
                "reason": None}
    if staged is None:
        return {"above": None, "below": None, "reason": "the plan rule (config/ideas.yaml staged) is not readable"}
    closed = [b for b in (daily_bars or []) if getattr(b, "ts", None) is not None and b.ts.date() < today]
    ctx = [c for c in daily_contexts(INDEX_SPOT_NAMES[INDEX_PLAN_SYMBOL], closed) if c.atr is not None] if closed else []
    if not ctx or ctx[-1].session != closed[-1].ts.date():
        return {"above": None, "below": None,
                "reason": "no daily ATR held for the last closed session (needs 15 stored daily candles)"}
    prev = ctx[-1]
    plan = index_levels(INDEX_PLAN_SYMBOL, prev, [], staged)
    day = prev.session.isoformat()
    source = f"Kite daily candles to {day} (stored), the 09:30 plan rule"
    return {"above": {"trigger": _source_level("previous-day high", plan["bullish_above"], f"Kite daily candle of {day} (stored)", day),
                      "steps": steps(plan["upside"], "previous-day high", plan["atr"], source, day, "+")},
            "below": {"trigger": _source_level("previous-day low", plan["bearish_below"], f"Kite daily candle of {day} (stored)", day),
                      "steps": steps(plan["downside"], "previous-day low", plan["atr"], source, day, "-")},
            "reason": None}


def morning_brief_block(backdrop: dict, calendar: dict, yesterday: dict, now: datetime, ladder: dict | None = None) -> dict:
    """T-1218: plain display copy and level selection from the existing plan read model only. T-2382: each side is the
    NIFTY level ladder (``nifty_ladder``: the same levels as the Desk's "Today's plan" strip); the option-interest
    levels (OI walls, max pain) stay as context beside it, never mixed into the ladder."""
    regime = backdrop["regime"]
    # T-1980: the bias is the regime owner's word (ideas.regime_vocab); a label it keeps without a direction
    # (HIGH_VOLATILITY, UNCERTAIN, ...) stays UNAVAILABLE with regime_vocab's plain reason naming the label.
    reason = regime.get("reasons", {}).get("canonical") or no_trend_reason(regime)
    bias = {"value": "UNAVAILABLE" if reason else regime.get("canonical"), "native": regime.get("native"),
            "source": regime.get("source") or "ideas service regime snapshot",
            "as_of": regime.get("as_of"), "stale": bool(regime.get("stale")), "stale_reason": regime.get("stale_reason"),
            "reason": reason}

    idx = backdrop["indices"].get("NIFTY") or {}
    source, stamp = idx.get("source") or idx.get("levels_source"), idx.get("as_of") or idx.get("levels_session")
    pdc_stale = bool(idx.get("stale")) if idx.get("pdc_source") == idx.get("source") else bool(idx.get("scanner_stale")) if "scanner" in str(idx.get("pdc_source") or "").lower() else False
    pdh_stale = bool(idx.get("scanner_stale")) if "scanner" in str(idx.get("pdh_source") or "").lower() else False
    pdl_stale = bool(idx.get("scanner_stale")) if "scanner" in str(idx.get("pdl_source") or "").lower() else False
    pdc = _source_level("previous close", idx.get("pdc"), idx.get("pdc_source") or source,
                        idx.get("pdc_as_of") or stamp, pdc_stale, idx.get("reasons", {}).get("pdc"))
    pdh = _source_level("previous-day high", idx.get("pdh"), idx.get("pdh_source") or source,
                        idx.get("pdh_as_of") or stamp, pdh_stale, idx.get("reasons", {}).get("pdh"))
    pdl = _source_level("previous-day low", idx.get("pdl"), idx.get("pdl_source") or source,
                        idx.get("pdl_as_of") or stamp, pdl_stale, idx.get("reasons", {}).get("pdl"))
    oi_source, oi_stamp = idx.get("source") or "Insight option context", idx.get("as_of") or idx.get("close_session")
    resistance = idx.get("resistance_wall") or {}
    support = idx.get("support_wall") or {}
    option_levels = [
        _source_level("OI resistance", resistance.get("strike"), oi_source, oi_stamp, bool(idx.get("stale")), idx.get("reasons", {}).get("resistance_wall")),
        _source_level("OI support", support.get("strike"), oi_source, oi_stamp, bool(idx.get("stale")), idx.get("reasons", {}).get("support_wall")),
        _source_level("max pain", idx.get("max_pain"), oi_source, oi_stamp, bool(idx.get("stale")), idx.get("reasons", {}).get("max_pain"))]
    ladder = ladder or {}
    # A trigger restates an existing previous-session level (PDC is the documented fallback when no ladder is held).
    fallback = {"above": pdh if pdh["value"] is not None else pdc, "below": pdl if pdl["value"] is not None else pdc}

    def side(direction: str) -> dict:
        held = ladder.get(direction)
        trigger, targets = (held["trigger"], held["steps"]) if held else (fallback[direction], [])
        if trigger["value"] is None:
            sentence = f"{direction}: no level on record ({trigger['reason']})"
        elif targets:
            sentence = " -> ".join([f"{direction} {trigger['text']}"] + [t["text"] for t in targets])
        else:
            why = ladder.get("reason") or f"the ladder has no step {direction} {trigger['text']}"
            sentence = f"{direction} {trigger['text']}: no further level {direction} is on record ({why})"
        return {"trigger": trigger, "next": targets, "text": sentence}

    vix = backdrop["india_vix"]
    pcr = idx
    pcr_value = _source_level("NIFTY PCR", pcr.get("pcr"), pcr.get("source"), pcr.get("as_of") or pcr.get("close_session"), bool(pcr.get("stale")), pcr.get("reasons", {}).get("pcr"))
    vix_value = _source_level("India VIX", vix.get("value"), vix.get("source"), vix.get("as_of"), bool(vix.get("stale")), vix.get("reasons", {}).get("value"))
    events = {"items": calendar.get("events_today") or [], "source": calendar.get("events_sources") or "config/event_calendar.yaml", "as_of": now.isoformat(),
              "reason": calendar.get("events_reason")}
    bans = {"items": calendar.get("fno_ban"), "source": calendar.get("fno_ban_label") or "F&O ban list",
            "as_of": now.isoformat(), "reason": calendar.get("reasons", {}).get("fno_ban")}
    ycounts = yesterday.get("counts") or {}
    wins, losses = ycounts.get("t1_before_stop"), ycounts.get("stop_first")
    yesterday_copy = {**yesterday, "wins": wins, "losses": losses,
                      "source": "ideas service session outcomes", "as_of": yesterday.get("as_of"),
                      "reason": yesterday.get("reasons", {}).get("total_r")}
    return {"bias": bias, "levels": {"above": side("above"), "below": side("below"),
                                     "option_interest": [v for v in option_levels if v["value"] is not None]},
            "india_vix": vix_value, "pcr": pcr_value, "events": events, "fno_ban": bans,
            "yesterday": yesterday_copy,
            "source": "GET /api/ideas/premarket-plan", "as_of": now.isoformat()}


# -- T-1448: the day's NIFTY plan, all session ------------------------------------------------------------------------
# The 09:30 INDEX_PLAN row lapses at its window close by the approval_lapse rule (config/ideas.yaml) and then leaves the
# Desk's watch lane and the paged inbox feeds; the morning brief is shown only before the open. This block keeps the day's
# plan readable all session: today's row read by its event id (never the paged feed), its status in words, the window
# close from the SAME lapse rule (monitor.cutoff_for, nothing re-decided here) and the last sessions' plans as history.
PLAN_HISTORY_SESSIONS = 5
PLAN_LOOKBACK_DAYS = 14   # calendar days searched for the last PLAN_HISTORY_SESSIONS plans (weekends, holidays)


def index_plan_window() -> Callable[[dict], datetime | None]:
    """When a plan's window closes: the lapse sweep's own rule (monitor.cutoff_for, config read once). The function
    returns None when the rule is unreadable."""
    try:
        from ideas.ideas import monitor
        cfg = monitor.load_monitoring()
    except Exception:   # noqa: BLE001 - display only: an unreadable rule shows no close time, never an error
        return lambda row: None

    def closes(row: dict) -> datetime | None:
        try:
            return monitor.cutoff_for(row, None, cfg)[0]
        except Exception:   # noqa: BLE001 - display only
            return None
    return closes


def read_index_plans(inbox: Any, today: date, window: Callable[[dict], datetime | None] | None = None,
                     history: int = PLAN_HISTORY_SESSIONS, lookback_days: int = PLAN_LOOKBACK_DAYS) -> dict:
    """Today's INDEX_PLAN row and the previous sessions' rows, each by its event id (Inbox.get / get_many), so newer rows
    never page it out. Each row gets ``window_closes_at`` (ISO) from ``window`` (default: the lapse rule). Read only."""
    window = window or index_plan_window()
    def with_window(row: dict | None) -> dict | None:
        if row is None:
            return None
        closes = window(row)
        return {**row, "window_closes_at": closes.isoformat() if closes else None}
    past_ids = [index_plan_event_id(today - timedelta(days=n)) for n in range(1, lookback_days + 1)]
    past = inbox.get_many(past_ids)
    return {"today": with_window(inbox.get(index_plan_event_id(today))),
            "history": [with_window(past[i]) for i in past_ids if i in past][:history]}


def _ist_hhmm(value: Any) -> str | None:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return ist_hhmm(stamp if stamp.tzinfo else stamp.replace(tzinfo=IST))   # a stored time without a zone is IST


def _levels_reason(payload: dict, crossed: str | None) -> str | None:
    """T-3030 (owner 6 Nov: the plan history read "above Not available · below Not available" on the gap days 2, 3 and
    5 Nov): why a stored plan shows no bullish / bearish level, in words, so every reader says it instead of a bare
    "Not available". None when both levels are shown."""
    if crossed:
        return crossed
    missing = [word for key, word in (("bullish_above", "bullish above"), ("bearish_below", "bearish below"))
               if _num(payload.get(key)) is None]
    return f"the stored plan has no {' and no '.join(missing)} level" if missing else None


def _plan_entry(row: dict, now: datetime) -> dict:
    from ideas.ideas.staged import band_crossed
    p = row.get("payload") or {}
    crossed = band_crossed(p)   # T-2664: a stored plan whose levels cross shows no levels, it says it is not clear
    closes = row.get("window_closes_at")
    stored = str(row.get("status") or "")
    lapsed_at = next((h.get("at") for h in reversed(row.get("history") or []) if h.get("to") == "LAPSED"), None)
    try:
        passed = closes is not None and now >= datetime.fromisoformat(closes)
    except ValueError:
        passed = False
    # PENDING while the window is open; LAPSED once the lapse sweep stored it or the window has passed (the same verdict
    # monitor.project_lapses shows at read time); a person's decision is kept as it is.
    status = stored if stored in ("APPROVED", "REJECTED") else "LAPSED" if stored == "LAPSED" or passed else "PENDING"
    contracts = {side: {"label": c.get("label"), "lot_size": c.get("lot_size")}
                 for side, c in (p.get("contracts") or {}).items() if isinstance(c, dict)}
    return {"event_id": row.get("event_id"), "session": p.get("session") or str(row.get("event_id", "")).rsplit(":", 1)[-1],
            "set_at": row.get("event_at"), "set_at_ist": _ist_hhmm(row.get("event_at")),
            "status": status, "inbox_status": stored or None, "info_only": stored == "INFO_ONLY" or p.get("approval") == "INFO_ONLY",
            "window_closes_at": closes, "window_closes_ist": _ist_hhmm(closes),
            "lapsed_at": (lapsed_at or closes) if status == "LAPSED" else None,
            "lapsed_at_ist": _ist_hhmm(lapsed_at or closes) if status == "LAPSED" else None,
            "levels": ({"bullish_above": None, "bearish_below": None, "upside": [], "downside": [],
                        "previous_close": _num(p.get("previous_close")), "atr": _num(p.get("atr"))} if crossed else
                       {"bullish_above": _num(p.get("bullish_above")), "bearish_below": _num(p.get("bearish_below")),
                        "upside": [v for v in (p.get("upside") or []) if _num(v) is not None],
                        "downside": [v for v in (p.get("downside") or []) if _num(v) is not None],
                        "previous_close": _num(p.get("previous_close")), "atr": _num(p.get("atr"))}),
            "band": "CROSSED" if crossed else "CLEAR",
            "levels_reason": _levels_reason(p, crossed),
            "contracts": {} if crossed else contracts, "contract_reasons": dict(p.get("contract_reasons") or {}),
            "text": f"Plan {crossed}." if crossed else (f"Bias: bullish above {_fmt(p.get('bullish_above'))}; bearish below {_fmt(p.get('bearish_below'))}."
                     if _num(p.get("bullish_above")) is not None and _num(p.get("bearish_below")) is not None else None)}


def session_plan_block(bias: dict, plans: dict | None, now: datetime, reason: str | None = None) -> dict:
    """T-1448: the bias (the brief's, with its as_of and stale flag) and the day's NIFTY plan with its status, levels and
    contracts, plus the last sessions' plans. ``plans`` = read_index_plans(...) or None when the inbox was unreadable."""
    today = now.date()
    stale, stale_reason = regime_freshness(bias.get("as_of"), bias.get("stale"), now)   # T-2818: the brief's one rule
    bias_out = {**bias, "stale": stale, "stale_reason": stale_reason}
    if plans is None:
        return {"bias": bias_out, "today": None, "history": [], "status": "UNAVAILABLE",
                "reason": reason or "the inbox could not be read", "source": "ideas service inbox (INDEX_PLAN by event id)",
                "as_of": now.isoformat()}
    row = plans.get("today")
    out = {"bias": bias_out, "today": _plan_entry(row, now) if row else None,
           "history": [_plan_entry(r, now) for r in plans.get("history") or [] if r],
           "source": "ideas service inbox (INDEX_PLAN by event id)", "as_of": now.isoformat()}
    if row is None:
        out.update(status="UNAVAILABLE", reason=reason or no_plan_reason(today))
    else:
        out.update(status=out["today"]["status"], reason=None)
    return out


def no_plan_reason(today: date, schedule: Any = None) -> str:
    """Why there is no NIFTY plan row for ``today`` (G7 #25: the "set at 09:30" wording only on a regular trading day)."""
    from ideas.ideas.staged import special_session_skip
    sched = schedule or shared.session.load()
    trading = sched.is_trading_day(today)
    if trading is None:
        return f"exchange calendar not verified for {today.isoformat()}: no NIFTY plan"
    if not trading:
        return "no session today: no NIFTY plan"
    skip = special_session_skip(today, sched)
    if skip:
        return f"{skip}: no NIFTY plan"
    return f"no NIFTY plan recorded today yet (it is set at {PLAN_AT:%H:%M} IST from the opening {MIN_OPENING_BARS} minutes)"


def recap_visible(now: datetime, schedule: Any = None) -> bool:
    """G7 #25: the evening recap shows once the market is quiet (shared.session.quiet_since: after the F&O close, all
    weekend / holiday); it was a 15:30 literal (shown 10 minutes before the F&O close; on Muhurat before the session)."""
    return shared.session.quiet_since(now, schedule) is not None


def evening_recap_block(outcomes: dict | None, session: date | None, now: datetime) -> dict:
    reason = "today's session outcomes are not available yet"
    if not isinstance(outcomes, dict) or not isinstance(outcomes.get("summary"), dict):
        return {"visible": recap_visible(now), "session": session.isoformat() if session else None,
                "ideas": None, "hits": None, "stops": None, "total_r": None, "biggest_mover": None,
                "source": "ideas service session outcomes", "as_of": None,
                "reasons": {"summary": reason}}
    counts = outcomes["summary"].get("counts") or {}
    live = [r for r in outcomes.get("items") or [] if r.get("provenance") == "LIVE"]
    settled = [r for r in live if _num(r.get("r_multiple")) is not None]
    biggest = max(settled, key=lambda r: abs(_num(r.get("r_multiple"))), default=None)
    # 29 Oct live: session_outcomes.summarise gives realised_r as {"sum", "n"}; reading it as a number always gave None
    realised = outcomes["summary"].get("realised_r")
    total = _num(realised.get("sum")) if isinstance(realised, dict) else None
    return {"visible": recap_visible(now),
            "session": outcomes.get("session") or (session.isoformat() if session else None),
            "ideas": counts.get("triggered"), "hits": counts.get("t1_before_stop"), "stops": counts.get("stop_first"),
            "total_r": total,
            "biggest_mover": ({"symbol": biggest.get("symbol"), "r": _num(biggest.get("r_multiple")),
                               "source": "ideas service session outcomes", "as_of": outcomes.get("as_of")}
                              if biggest else None),
            "source": "ideas service session outcomes", "as_of": outcomes.get("as_of"),
            "reasons": {} if total is not None else {"total_r": "no settled live idea has a computable R"}}


# -- (f) checklist ---------------------------------------------------------------------------------------------------------
def checklist_block(kite_state: str | None, go_no_go: dict | None, scanner: dict | None, mode: dict | None, quiet: dict | None,
                    calendar: dict | None = None) -> list[dict]:
    items = []
    # T-826: Insight's /health also says WHEN today's session was saved (`kite_login_timing`); the router passes both
    login = kite_state.get("login") if isinstance(kite_state, dict) else None
    kite_state = kite_state.get("state") if isinstance(kite_state, dict) else kite_state
    ks = str(kite_state).upper() if kite_state else None
    items.append({"id": "kite", "label": "Kite connected", "state": "OK" if ks in ("VALID", "CONNECTED") else "UNKNOWN" if ks in (None, "UNVERIFIED", "UNREACHABLE") else "BLOCK",
                  "detail": f"Kite token state: {ks}" if ks else "token state unknown (Insight data service not answering)"})
    if isinstance(login, dict):
        early = login.get("in_flush_window")
        items.append({"id": "kite_login", "label": "Kite login time", "state": "WARN" if early else "OK" if early is False else "UNKNOWN",
                      "detail": login.get("detail") or "session save time unknown"})
    gv = (go_no_go or {}).get("verdict")
    items.append({"id": "go_no_go", "label": "Morning go/no-go", "state": "OK" if gv == "GO" else "BLOCK" if gv == "NO-GO" else "UNKNOWN",
                  "detail": (f"{gv} at {go_no_go.get('at')}" if gv else (go_no_go or {}).get("reason") or "no go/no-go result is readable")})
    if isinstance(scanner, dict) and scanner.get("engine") != "UNREACHABLE":
        em, es = scanner.get("mode"), bool(scanner.get("stale"))
        state, detail = ("WARN", f"engine mode {em}: scanner stale") if es else ("OK", f"engine mode {em}") if em else ("UNKNOWN", "engine mode not reported")
    else:
        state, detail = "UNKNOWN", "signal engine not answering"
    items.append({"id": "engine", "label": "Engine mode", "state": state, "detail": detail})
    items.append({"id": "session", "label": "Exchange session", "state": "OK" if (mode or {}).get("mode") in ("PRE_OPEN", "LIVE") else "UNKNOWN" if not mode or mode.get("mode") == "UNKNOWN" else "WARN",
                  "detail": (mode or {}).get("label") or "session mode unknown"})
    items.append({"id": "quiet", "label": "Alert quiet window", "state": "INFO" if quiet else "UNKNOWN",
                  "detail": (f"New idea alerts are collected silently {quiet['from']}-{quiet['to']} IST ({quiet['minutes']} min)" if quiet
                             else "quiet window not configured")})
    # T-766 (C-08): the verified holiday calendar must reach far enough ahead (fails closed beyond it)
    items.append({"id": "calendar", "label": "Holiday calendar", "state": (calendar or {}).get("state") or "UNKNOWN",
                  "detail": (calendar or {}).get("detail") or "holiday calendar coverage not readable"})
    return items


def quiet_window(risk: dict | None, alerts: dict | None, day: date | None = None, schedule: Any = None) -> dict | None:
    """The opening quiet window for the checklist (display only): [market open, open + minutes), the same rule as
    alert_budget.quiet_window. T-913: risk.yaml idea_gate.market_open_ist is a session-schedule anchor ('CM_CAS.open',
    T-873) resolved with shared.session.resolve_time for ``day``'s era; the old HH:MM-only match swallowed the anchor
    and always read "not configured". None when the window is 0 minutes or the open cannot be resolved."""
    minutes = _num(((alerts or {}).get("opening_quiet") or {}).get("minutes"))
    start = (((risk or {}).get("idea_gate") or {}).get("market_open_ist"))
    if minutes is None or minutes <= 0 or start in (None, ""):
        return None
    try:
        import shared.session
        opens = shared.session.resolve_time(start, day or clk.now(IST).date(), schedule)
    except Exception:   # noqa: BLE001 - display only: an unreadable value or schedule reads "not configured"
        return None
    if opens is None:   # no schedule era / segment covers the day
        return None
    t0 = opens.hour * 60 + opens.minute
    t1 = t0 + int(minutes)
    return {"from": f"{t0 // 60:02d}:{t0 % 60:02d}", "to": f"{t1 // 60:02d}:{t1 % 60:02d}", "minutes": int(minutes)}


def read_go_no_go(verify_dir: Path | None = None) -> dict:
    """Latest /var/log/marketmind/verify/go-no-go-*.md (written by scripts/go_no_go.py). Unreadable => reason, never a guess."""
    base = Path(verify_dir or os.environ.get(VERIFY_DIR_ENV) or VERIFY_DIR_DEFAULT)
    try:
        files = sorted(p for p in base.iterdir() if _GO_FILE.match(p.name))
        if not files:
            return {"verdict": None, "reason": "no go/no-go result file found"}
        latest = files[-1]
        head = latest.read_text(encoding="utf-8", errors="replace")[:400]
    except OSError:
        return {"verdict": None, "reason": "go/no-go folder not readable from here"}
    m = re.match(r"# Morning go/no-go - (NO-GO|GO)\b", head)
    stamp = _GO_FILE.match(latest.name)
    at = f"{stamp.group(1)[6:8]}/{stamp.group(1)[4:6]} {stamp.group(2)[:2]}:{stamp.group(2)[2:4]}" if stamp else None
    return {"verdict": m.group(1) if m else None, "at": at, "reason": None if m else "latest go/no-go file has no verdict line"}


def plan_events(today: date, inp: dict) -> list[dict]:
    """T-2684: the dated events from today for EVENTS_LOOKAHEAD_DAYS (event_check.day_events: the official calendar,
    the market event downloads, the exchange calendar). An unreadable schedule keeps the calendar and download rows."""
    from ideas.ideas.event_check import day_events
    end = today + timedelta(days=EVENTS_LOOKAHEAD_DAYS)
    kwargs = {"calendar": inp.get("events") or [], "store_rows": inp.get("store_events"), "schedule": inp.get("schedule")}
    try:
        return day_events(today, end, **kwargs)
    except Exception:   # noqa: BLE001 - display only: the schedule could not be read; the dated rows still show
        _log.warning("premarket_plan_day_events_failed", exc_info=True)
        return day_events(today, end, **kwargs, exchange=False)


# -- the plan --------------------------------------------------------------------------------------------------------------
def held_overnight_block(rows: list[dict] | None, gift: dict | None) -> dict:
    """T-3167 (owner 7 Nov 2026: keep GIFT NIFTY in check for predictions): each open idea whose plan holds to the next open, with
    market-data's one implied-gap estimate for that open and whether it is with or against the idea's side. A statement only: it
    changes no alert, exit or gate. A read made for the session the idea opened in says nothing about its next open."""
    out = []
    for row in rows or []:
        state = row.get("exit_state") or {}
        if not holds_overnight(state):
            continue
        held = f"held to {state[HOLD_UNTIL]}" if state.get(HOLD_UNTIL) else "held to the open"   # T-3165
        contract = row.get("contract") or {}
        name = contract.get("label") or row.get("symbol")
        gap = gift.get("implied_gap_pct") if gift and gift.get("status") == "OK" else None
        fresh = isinstance(gap, (int, float)) and str(gift.get("target_session") or "") > str(row.get("opened_session") or "")
        if not fresh:
            out.append({"idea_id": row.get("idea_id"), "gap_side": None, "line": f"{name}, {held}: no GIFT NIFTY read for that open yet"})
            continue
        bullish = contract.get("option_type") != "PE"
        side = "flat" if gap == 0 else "with" if (gap > 0) == bullish else "against"
        words = {"flat": "no gap", "with": "with this idea", "against": "against this idea"}[side]
        out.append({"idea_id": row.get("idea_id"), "gap_side": side,
                    "line": f"{name}, {held}: GIFT NIFTY points to an open about {gap:+.1f}%, {words} ({gift.get('label')}, not a forecast)"})
    return {"count": len(out), "rows": out}


def build_plan(inp: dict, now: datetime | None = None) -> dict:
    now = (now or clk.now()).astimezone(IST)
    today = now.date()
    scanner = inp.get("scanner") if isinstance(inp.get("scanner"), dict) else None
    scan_ctx = {r.get("symbol"): r for r in (scanner or {}).get("context") or [] if isinstance(r, dict)}
    daily = inp.get("daily") if isinstance(inp.get("daily"), dict) else {}
    close = closed_session(now)
    backdrop = {s: backdrop_index(s, (inp.get("contexts") or {}).get(s), scan_ctx.get(SCANNER_INDEX_NAMES.get(s, s)) or scan_ctx.get(s),
                                  previous_session_levels(daily.get(s), today), close)
                for s in INDICES}
    risk, banned = inp.get("risk"), inp.get("banned")
    yesterday = recap_block(inp.get("outcomes"), inp.get("outcomes_date"))
    plan = {
        "schema": SCHEMA, "label": LABEL, "as_of": now.isoformat(), "session": today.isoformat(),
        "session_mode": (inp.get("mode") or {}).get("mode") if isinstance(inp.get("mode"), dict) else None,
        "backdrop": {"indices": backdrop, "regime": regime_block(inp.get("regime"), inp.get("regime_at"), now), "india_vix": vix_block(inp.get("indices"))},
        "risk": risk_block(risk, inp.get("budget")),
        "calendar": calendar_block(today, plan_events(today, inp), banned, inp.get("ban_note"), inp.get("holidays"),
                                   inp.get("ban_label"), next_session_after_close(now, inp.get("holidays")),
                                   inp.get("store_events_reason")),
        "watch": watch_block(inp.get("picks"), scanner, banned),
        "yesterday": yesterday,
        "checklist": checklist_block(inp.get("kite_state"), inp.get("go_no_go"), scanner, inp.get("mode"), quiet_window(risk, inp.get("alerts"), today),
                                     inp.get("calendar")),
        "notes": ["Built only from data the ideas service already holds; nothing here calls Kite, approves a trade or places an order.",
                  "Trigger lines restate existing levels (entry, stop, targets, PDH, PDL, PDC); they are not new rules or signals."],
    }
    plans = inp.get("index_plans") if isinstance(inp.get("index_plans"), dict) else None
    ladder = nifty_ladder(daily.get(INDEX_PLAN_SYMBOL), today, (plans or {}).get("today"), _staged_params(inp.get("staged")))
    plan["morning_brief"] = morning_brief_block(plan["backdrop"], plan["calendar"], yesterday, now, ladder)
    plan["evening_recap"] = evening_recap_block(inp.get("today_outcomes"), inp.get("today_outcomes_date"), now)
    plan["session_plan"] = session_plan_block(plan["morning_brief"]["bias"], plans, now,
                                              None if plans is not None else "the ideas service inbox could not be read")
    # T-2771: Tomorrow's watchlist (RESEARCH): the stored list with the GIFT NIFTY implied gap of the same session
    from ideas import tomorrow_watchlist_read
    gift = (inp.get("indices") or {}).get("gift_nifty") if isinstance(inp.get("indices"), dict) else None
    plan["tomorrow_watchlist"] = tomorrow_watchlist_read.view_of(inp.get("watchlist"), gift, now)
    plan["morning_brief"]["watchlist"] = {k: plan["tomorrow_watchlist"].get(k) for k in ("state", "text", "count", "previous")}
    plan["held_overnight"] = held_overnight_block(inp.get("held_overnight"), gift)
    return plan


Source = Callable[[], Awaitable[Any]]


class PremarketPlanService:
    """Gathers the inputs from injected async sources (each may raise: that source becomes unavailable) and caches the plan.

    T-966 (17 Oct live: GET /premarket-plan took 5.9 s and held the Desk's "Today's plan" row): a plan older than
    cache_seconds but younger than ``serve_while_rebuilding_seconds`` is returned at once, with ``rebuilding: true`` and
    its own ``as_of`` (never re-stamped), while ONE background build replaces it. Older than that, or no plan yet, the
    read waits for the build as before (0 = always wait).

    T-2216 (perf probe 30 Oct 20:27-03:00 IST: the half-hourly first read 3.1-3.3 s, once the plan was just over
    serve_while_rebuilding_seconds old, so the read waited for all 14 sources, the engine scanner and Insight health
    each up to their 3 s deadline): off-market (shared.session.quiet_since: no price, scan or tick can change) a plan
    built inside the current quiet spell is served at once at ANY age, marked ``rebuilding`` with its own ``as_of``,
    while the one background build replaces it. In the session, and when the calendar cannot say (None), the window
    above holds as before.

    5 Nov 2026 (live 01:19: the jobs service built tomorrow's watchlist into the paper-ledger file after the plan was
    built, and the next read still said "not built yet"): off-market is quiet for prices, NOT for the after-close jobs,
    which write the paper-ledger file the plan reads. ``stamp`` (a cheap, synchronous version of those jobs-written
    files, read_flights.sqlite_stamp) is taken when a build starts; a kept plan whose stamp has moved is never served
    while it rebuilds: the read waits for the build, so a job's new rows show on the very next read."""

    def __init__(self, sources: dict[str, Source], cache_seconds: float = 15.0, clock: Callable[[], datetime] | None = None,
                 serve_while_rebuilding_seconds: float = 0.0, stamp: Callable[[], Any] | None = None) -> None:
        self.sources, self.cache_seconds = sources, cache_seconds
        self.serve_while_rebuilding_seconds = serve_while_rebuilding_seconds
        self.stamp = stamp
        self._stamp_at_build: Any = None
        self.clock = clock or clk.now
        self._cached: tuple[float, dict] | None = None
        self._built_at: datetime | None = None   # T-2216: when the cached plan's build started (self.clock)
        self._lock = asyncio.Lock()
        self._rebuild: asyncio.Task | None = None

    async def _one(self, name: str) -> Any:
        try:
            return await asyncio.wait_for(self.sources[name](), timeout=8.0)
        except Exception as exc:   # noqa: BLE001 - one missing source must not break the plan
            _log.warning("premarket_plan_source_unavailable source=%s error=%s", name, type(exc).__name__)
            return None

    async def plan(self) -> dict:
        hit = self._cached
        age = clk.monotonic() - hit[0] if hit else None
        if hit and self.cache_seconds <= age and self._stamp_kept() \
                and (age < self.serve_while_rebuilding_seconds or self._quiet_kept()):
            loop = asyncio.get_running_loop()
            if self._rebuild is None or self._rebuild.done() or self._rebuild.get_loop() is not loop:
                self._rebuild = loop.create_task(self._build())
                self._rebuild.add_done_callback(lambda t: t.cancelled() or t.exception())
            return {**hit[1], "rebuilding": True}
        return await self._build()

    def _read_stamp(self) -> Any:
        if self.stamp is None:
            return None
        try:
            return self.stamp()
        except Exception as exc:   # noqa: BLE001 - a missing file is None in the stamp; this is a broken seam, said
            _log.warning("premarket_plan_stamp_unreadable error=%s", type(exc).__name__)
            return ("unreadable", type(exc).__name__)

    def _stamp_kept(self) -> bool:
        """The jobs-written files the kept plan was built from are unchanged (no stamp given: always kept)."""
        return self.stamp is None or self._read_stamp() == self._stamp_at_build

    def _quiet_kept(self) -> bool:
        """T-2216: the cached plan was built inside the current quiet spell (fails closed: None means in session or
        unverified, so the read waits for the build)."""
        built = self._built_at
        if built is None:
            return False
        since = shared.session.quiet_since(self.clock())
        return since is not None and built >= since

    async def _build(self) -> dict:
        async with self._lock:
            if self._cached and clk.monotonic() - self._cached[0] < self.cache_seconds:
                return self._cached[1]
            started = self.clock()   # T-2216: a plan whose sources were read before the close never counts as quiet
            stamp = self._read_stamp()   # before the sources are read: a write during the build moves it again
            names = [n for n in self.sources if n != "static"]
            values = dict(zip(names, await asyncio.gather(*(self._one(n) for n in names))))
            inp: dict[str, Any] = dict((await self._one("static")) or {}) if "static" in self.sources else {}
            inp.update(contexts=values.get("contexts"), scanner=values.get("scanner"), picks=values.get("picks"),
                       indices=values.get("indices"), budget=values.get("budget"), mode=values.get("mode"),
                       kite_state=values.get("kite_state"), go_no_go=values.get("go_no_go"), daily=values.get("daily"),
                       index_plans=values.get("index_plans"), watchlist=values.get("watchlist"), held_overnight=values.get("held_overnight"))
            try:   # T-766: verified holiday calendar coverage (the single effective-dated schedule, D-003)
                import shared.session
                inp["calendar"] = shared.session.load().coverage(self.clock().astimezone(IST).date())
            except Exception:   # noqa: BLE001 - unreadable = UNKNOWN on the checklist, never an error
                inp["calendar"] = None
            reg = values.get("regime") or {}
            inp.update(regime=reg.get("snapshot"), regime_at=reg.get("captured_at"))
            ban = values.get("ban") or {}
            inp.update(banned=ban.get("symbols"), ban_note=ban.get("note") or ("ban list not available" if not ban else None),
                       ban_label=ban.get("label"))
            out = values.get("outcomes") or {}
            inp.update(outcomes=out.get("body"), outcomes_date=out.get("date"),
                       today_outcomes=out.get("today_body"), today_outcomes_date=out.get("today_date"))
            plan = build_plan(inp, self.clock())
            self._cached, self._built_at, self._stamp_at_build = (clk.monotonic(), plan), started, stamp
            return plan
