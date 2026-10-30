"""T-409 / U1 (user 8 Oct 2026): the NIFTY market-context card.

T-2144 (owner 29 Oct 2026): the old NIFTY decision engine is retired. orchestrator/nifty_context_source.py records the
context each refresh from data the system already owns (Kite NIFTY 5-minute bars through the one bar path, the live
regime classifier, market-data's spot and option chain for the single-source integrity checks U2) and this module
holds its pure parts: the summary in context words, key levels, the recorded payload and, at read time, the staged
NIFTY ideas open today with whether the context agrees (labels only: never an approval, a rank, a gate or a sound).
Insight OI levels (support/resistance walls, PCR, max pain) are labelled Kite-derived. The engine's direction
strength, forecast, 15-minute regime, 60-minute trend and breadth had no other source: the summary says
"not available" for them.

U3: on the last trading day before a weekend or holiday, from 15:15 IST, an open staged NIFTY idea gets a notice that the
plan says exit before the weekend/holiday. Nothing is force-closed; a carried result is reported separately.

U5 (promotion rule, approved 8 Oct): no NIFTY entry logic is built here. New or changed NIFTY entry/levels logic is a
family in the ideas engine, silent (UNPROVEN, shadow) until >= 200 replay trades over >= 60 sessions and >= 20 live
shadow sessions pass the design's 10 metrics (docs/designs/T-409-nifty-engine-design.md section 7). This module and its
source have no alert path; test_t409_nifty_context.py guards it.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any, Iterable

import market_schedule
from orchestrator.clock import IST   # the one IST zone (was a second fixed-offset constant here)
from orchestrator.ideas.lifecycle import STAGED_FAMILIES
from orchestrator.market_context import closed_market_since
KIND = "NIFTY_MARKET_CONTEXT"
OPEN_EXCLUDED = frozenset({"CLOSED", "EXPIRED", "WITHDRAWN"})
AGREES, DISAGREES, UNAVAILABLE = "AGREES", "DISAGREES", "UNAVAILABLE"
INSIGHT_LABEL = "Insight (computed from Kite data: not an independent source)"
LABEL_NOTE = "Context label only: it never approves, ranks, gates or sounds an idea (U1)."


def real(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def key_levels(closed: list[Any], now: datetime, session_open: datetime, *, support: float | None = None,
               resistance: float | None = None, atr: float | None = None, or_minutes: int = 15) -> dict:
    """Previous session high/low/close and today's opening range from closed Kite 5-minute index bars."""
    today = now.astimezone(IST).date()
    by_day: dict[date, list[Any]] = {}
    for c in closed:
        by_day.setdefault(c.open_time.astimezone(IST).date(), []).append(c)
    previous_days = sorted(d for d in by_day if d < today)
    prev = None
    if previous_days:
        bars = sorted(by_day[previous_days[-1]], key=lambda c: c.open_time)
        prev = {"date": previous_days[-1].isoformat(), "high": max(c.high for c in bars),
                "low": min(c.low for c in bars), "close": bars[-1].close,
                "basis": "Kite 5-minute index bars (last bar close; the official close can differ)"}
    session = [c for c in closed if c.open_time >= session_open]
    window_end = session_open + timedelta(minutes=or_minutes)
    in_window = [c for c in session if c.open_time < window_end]
    opening_range = None
    if in_window:
        opening_range = {"high": max(c.high for c in in_window), "low": min(c.low for c in in_window),
                         "minutes": or_minutes, "complete": any(c.close_time >= window_end for c in in_window)
                         and all(c.close_time <= now for c in in_window)}
    return {"previous_day": prev, "opening_range": opening_range,
            "day_open": session[0].open if session else None,
            "nearest_support": support, "nearest_resistance": resistance, "atr_5m": atr}


NOT_AVAILABLE = "not available"
BIAS_OF_TREND = {"TREND_UP": "BULLISH", "TREND_DOWN": "BEARISH"}


def summary(*, close: float, regime: dict, support: float | None, resistance: float | None) -> dict:
    """The live regime in context words. The bias is the regime's direction in the one regime vocabulary
    (regime_vocab: TREND_UP / TREND_DOWN; RANGE and unmapped labels give no direction, never guessed). The retired
    engine's direction strength, forecast, 15-minute regime, 60-minute trend and breadth have no other source and
    are reported as not available (T-2144)."""
    from orchestrator.regime_vocab import to_canonical
    bias = BIAS_OF_TREND.get(to_canonical(regime.get("regime"))["canonical"], "NEUTRAL")
    text = {"BULLISH": "Trend up", "BEARISH": "Trend down"}.get(bias, "No clear direction")
    if bias == "BULLISH" and real(resistance):
        text += f", next resistance {resistance:,.2f}"
    elif bias == "BEARISH" and real(support):
        text += f", next support {support:,.2f}"
    return {"bias": bias, "text": text, "close": close, "basis": "live regime of Kite NIFTY 5-minute bars",
            "regime": regime.get("regime"), "regime_confidence": regime.get("confidence"),
            "not_available": {name: NOT_AVAILABLE for name in
                              ("strength", "forecast", "regime_15m", "trend_60m", "breadth")}}


def build_payload(*, now: datetime, summary_block: dict, levels: dict, integrity: dict, source_state: dict | None,
                  risk_notes: list[str]) -> dict:
    """The recorded context payload (nifty_context_source; storage nifty_contexts)."""
    source = source_state or {}
    return {"kind": KIND, "as_of": now.isoformat(), "information_only": True, "entry_alerts": False,
            "decision_basis": "U1 (user 8 Oct 2026): market-context card; labels staged NIFTY ideas; never an entry, "
                              "an approval or a sound",
            "source": {"state": source.get("state", "UNKNOWN"), "keys": source.get("keys", []),
                       "label": source.get("label", "Live source state not supplied")},
            "summary": summary_block, "levels": levels, "integrity": integrity,
            "notes": list(risk_notes)}


# ── read-time assembly: staged NIFTY ideas, Insight levels, U3 notice ───────────────────────────────────────────────

def _is_nifty(idea: dict) -> bool:
    contract = idea.get("contract") or {}
    names = {str(idea.get("symbol") or "").upper(), str(contract.get("underlying") or "").upper()}
    return bool(names & {"NIFTY", "NIFTY 50"})


def idea_bias(idea: dict) -> str | None:
    option_type = str((idea.get("contract") or {}).get("option_type") or "").upper()
    if option_type in ("CE", "PE"):
        return "BULLISH" if option_type == "CE" else "BEARISH"
    family = idea.get("family")
    return {"STAGED_BREAKOUT": "BULLISH", "STAGED_BREAKDOWN": "BEARISH"}.get(family)


def open_staged_nifty(ideas: Iterable[dict], today: date) -> list[dict]:
    """Staged NIFTY ideas that are open: opened today, or carried from an earlier session and still ACTIVE."""
    out = []
    for idea in ideas:
        if idea.get("family") not in STAGED_FAMILIES or not _is_nifty(idea):
            continue
        status = str(idea.get("status") or "")
        if status in OPEN_EXCLUDED:
            continue
        opened = str(idea.get("opened_session") or "")
        if opened == today.isoformat() or status == "ACTIVE":
            out.append(idea)
    return out


def label(context: dict | None, idea: dict, *, stale: bool, closed: bool = False) -> dict:
    """AGREES / DISAGREES / UNAVAILABLE with the reason. Evidence fails closed: no label without a fresh context
    whose blocking integrity checks all passed."""
    side = idea_bias(idea)
    if context is None:
        return {"agreement": UNAVAILABLE, "why": "no NIFTY context recorded yet"}
    if stale:
        return {"agreement": UNAVAILABLE, "why": "the NIFTY context is stale"}
    integrity = context.get("integrity") or {}
    if integrity.get("status") != "PASS":
        return {"agreement": UNAVAILABLE,
                "why": f"data integrity {integrity.get('status', 'UNKNOWN')}: "
                       + (", ".join(integrity.get("failed") or integrity.get("unavailable") or []) or "not checked")}
    bias = (context.get("summary") or {}).get("bias")
    if side is None:
        return {"agreement": UNAVAILABLE, "why": "the idea's direction is unknown"}
    if bias not in ("BULLISH", "BEARISH"):
        return {"agreement": UNAVAILABLE, "why": "the context has no clear direction"}
    basis = " (market closed: the last session's context)" if closed else ""
    return {"agreement": AGREES if bias == side else DISAGREES,
            "why": f"context {bias.lower()}, idea {side.lower()}{basis}"}


def pre_break_notice(now: datetime, open_count: int, schedule: market_schedule.Schedule | None = None) -> dict | None:
    """U3: from the INDEX frozen-window start (config/session_schedule.yaml INDEX.frozen: 15:15 IST in the CAS eras;
    G7: read from the day's schedule, was a 15:15 literal) on the last trading day before a weekend or holiday,
    when staged NIFTY ideas are open. A day whose era has no frozen window gives no notice (nothing to anchor it to)."""
    if open_count <= 0:
        return None
    sched = schedule or market_schedule.load()
    ist = now.astimezone(IST)
    day = ist.date()
    if sched.is_trading_day(day) is not True:
        return None
    frozen = sched.window(day, "INDEX", "frozen")
    if frozen is None or ist.time().replace(tzinfo=None) < frozen[0]:
        return None
    nxt = day + timedelta(days=1)
    upcoming = sched.is_trading_day(nxt)
    if upcoming is None:
        return {"kind": "CALENDAR_UNVERIFIED", "text": f"Holiday calendar unverified for {nxt.isoformat()}: cannot "
                                                       "tell whether a weekend or holiday follows."}
    if upcoming:
        return None
    what = "weekend" if sched.day_state(nxt) == market_schedule.WEEKEND else "holiday"   # T-1641: the reader's answer
    return {"kind": f"PRE_{what.upper()}", "next_non_trading_day": nxt.isoformat(),
            "text": f"{frozen[0]:%H:%M}: plan says exit before the {what}. Nothing is closed automatically; a carried result is "
                    f"reported separately ({open_count} staged NIFTY idea(s) open)."}


def insight_levels(market_context: dict | None) -> dict:
    """Condense the Insight market-context answer (orchestrator/market_context.py) to the card's OI levels."""
    mc = market_context or {}
    if not mc.get("available"):
        return {"available": False, "reason": mc.get("reason", "INSIGHT_UNAVAILABLE"), "source_label": INSIGHT_LABEL}
    walls = mc.get("walls") or {}
    return {"available": True, "source_label": INSIGHT_LABEL, "source": mc.get("source"), "as_of": mc.get("as_of"),
            "stale": mc.get("stale"), "oi_support": walls.get("support"), "oi_resistance": walls.get("resistance"),
            "pcr": mc.get("pcr"), "max_pain": mc.get("max_pain"), "previous_close": mc.get("previous_close"),
            "expiry": mc.get("expiry")}


def assemble(context: dict | None, ideas: Iterable[dict], insight: dict | None, now: datetime,
             stale_after_seconds: float, schedule: market_schedule.Schedule | None = None) -> dict:
    """What GET /api/orchestrator/nifty-context answers. Read-only."""
    age, as_of = None, None
    if context and context.get("as_of"):
        try:
            as_of = datetime.fromisoformat(context["as_of"])
            age = (now - as_of).total_seconds()
        except (TypeError, ValueError):
            age, as_of = None, None
    # G7 #14: off-market the last session's context is the last close data (it cannot change before the next
    # pre-open), not stale; in session the age rule applies
    closed = as_of is not None and closed_market_since(as_of, now, schedule) is not None
    stale = not closed and (age is None or age > stale_after_seconds)
    today = now.astimezone(IST).date()
    staged = open_staged_nifty(ideas, today)
    labelled = [{"idea_id": i.get("idea_id"), "status": i.get("status"), "family": i.get("family"),
                 "side": idea_bias(i), "contract": (i.get("contract") or {}).get("label")
                 or (i.get("contract") or {}).get("tradingsymbol"),
                 "opened_session": i.get("opened_session"), "carried": str(i.get("opened_session")) != today.isoformat(),
                 "context": label(context, i, stale=stale, closed=closed)} for i in staged]
    out = dict(context) if context else {"kind": KIND, "available": False, "reason": "NO_CONTEXT_YET",
                                         "information_only": True, "entry_alerts": False}
    out.update({"age_seconds": round(age, 1) if age is not None else None, "stale": stale, "market_closed": closed,
                "closed_label": "Market closed: last session's context" if closed else None,
                "insight": insight_levels(insight), "staged_nifty_ideas": labelled, "label_note": LABEL_NOTE,
                "pre_break_notice": pre_break_notice(now, len(staged), schedule)})
    return out
