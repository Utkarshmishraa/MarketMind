"""T-409 / U1 (user 8 Oct 2026): the NIFTY market-context card.

T-2144 (owner 29 Oct 2026): the old NIFTY decision engine is retired. ideas/nifty_context_source.py records the
context each refresh from data the system already owns (Kite NIFTY 5-minute bars through the one bar path, the live
regime classifier, market-data's spot and option chain for the single-source integrity checks U2) and this module
holds its pure parts: the summary in context words, key levels, the recorded payload and the label whether a
context agrees with an idea's direction (the paper replay's NIFTY filter; a label only: never an approval, a rank, a
gate or a sound). The engine's direction strength, forecast, 15-minute regime, 60-minute trend and breadth had no
other source: the summary says "not available" for them. T-3266 deleted GET /api/ideas/nifty-context (its read-time
assembly: staged NIFTY ideas, Insight OI levels, the pre-weekend notice) with the old Desk.

U5 (promotion rule, approved 8 Oct): no NIFTY entry logic is built here. New or changed NIFTY entry/levels logic is a
family in the ideas engine, silent (UNPROVEN, shadow) until >= 200 replay trades over >= 60 sessions and >= 20 live
shadow sessions pass the design's 10 metrics (docs/designs/T-409-nifty-engine-design.md section 7). This module and its
source have no alert path; test_t409_nifty_context.py guards it.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any

from ideas.clock import IST   # the one IST zone (was a second fixed-offset constant here)
KIND = "NIFTY_MARKET_CONTEXT"
AGREES, DISAGREES, UNAVAILABLE = "AGREES", "DISAGREES", "UNAVAILABLE"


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
    from ideas.regime_vocab import to_canonical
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


# ── the label the paper replay scores with (ideas/paper_replay.py) ─────────────────────────────────────────────────

def idea_bias(idea: dict) -> str | None:
    option_type = str((idea.get("contract") or {}).get("option_type") or "").upper()
    if option_type in ("CE", "PE"):
        return "BULLISH" if option_type == "CE" else "BEARISH"
    family = idea.get("family")
    return {"STAGED_BREAKOUT": "BULLISH", "STAGED_BREAKDOWN": "BEARISH"}.get(family)


def label(context: dict | None, idea: dict, *, stale: bool) -> dict:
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
    return {"agreement": AGREES if bias == side else DISAGREES, "why": f"context {bias.lower()}, idea {side.lower()}"}
