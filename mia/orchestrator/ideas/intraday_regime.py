"""T-1354: the current intraday market regime, with its age, for the staged lane's ideas and the backtest gate.

Live engine review 22 Oct 2026: every gate verdict said RANGE|NORMAL_VOL "as of previous close 21 Oct" all day while the
live regime snapshot (orchestrator/ideas/regime.py, NIFTY 5-minute evidence) said BREAKDOWN_FORMING; 167 PE vs 32 CE ideas.
The intraday direction never reached the idea or the verdict.

* Correctness (always on): every entry event (IDEA / ACTIVATED / NEW_IDEA) and every backtest-gate verdict carries the
  current regime snapshot in the gate vocabulary (``regime_vocab``) with its capture time and age. A snapshot older
  than ``intraday_regime.max_age_minutes`` (UNCALIBRATED) is labelled STALE and the previous close's daily regime (the
  gate's own cell key) is named instead, labelled as such. Nothing is guessed.
* The idea's direction against the current regime is a label (always on): AGAINST / WITH / NEUTRAL / UNKNOWN.
* Holding an idea that runs AGAINST a fresh current regime is a rule change (approve-first): ``hold_against`` ships
  false. When true, such entries are shown as information, not approvable. A stale or missing regime never holds.
The backtest cells stay keyed on the previous close's daily regime: they were built on that daily classification, so
re-keying them on an intraday label would read cells of a different meaning (that needs a rebuilt backtest, not a
relabel). Replay comparison: docs/reviews/2026-10/t1354-intraday-regime.md.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from orchestrator.ideas.direction_arbiter import WORD, direction

_log = logging.getLogger(__name__)   # routed to the central Operations collector by market_observability

DEFAULTS = {"max_age_minutes": 15.0, "hold_against": False}
INTRADAY_KEY = "intraday_regime"
TREND_DIRECTION = {"TREND_UP": 1, "TREND_DOWN": -1, "RANGE": 0}
AGAINST, WITH, NEUTRAL, UNKNOWN = "AGAINST", "WITH", "NEUTRAL", "UNKNOWN"
CURRENT, PREVIOUS_CLOSE, NONE = "CURRENT_INTRADAY", "PREVIOUS_CLOSE", "NONE"


def settings(params: dict | None = None) -> dict:
    """``intraday_regime`` from config/ideas.yaml; unreadable -> defaults (hold off, labels on)."""
    try:
        if params is None:
            from orchestrator.ideas.params import load_params
            params = load_params()
        block = params.get("intraday_regime") or {}
        return {"max_age_minutes": float(block.get("max_age_minutes", DEFAULTS["max_age_minutes"])),
                "hold_against": block.get("hold_against") is True}
    except Exception:  # noqa: BLE001 - a default-off rule stays off when its config cannot be read
        _log.warning("intraday_regime_config_unreadable", exc_info=True)
        return dict(DEFAULTS)


def _parse(value) -> datetime | None:
    if not value:
        return None
    try:
        out = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return out if out.tzinfo else out.replace(tzinfo=timezone.utc)


def current(snapshot: dict | None, now: datetime, cfg: dict, previous_close: dict | None = None) -> dict:
    """The regime an idea or verdict is judged against now. ``snapshot``: ``regime_vocab.evidence_regime`` block
    (canonical / native / as_of / confidence) or None. ``previous_close``: {"market_trend", "session"} of the gate's
    daily regime (the fallback, labelled). Returns basis CURRENT_INTRADAY (fresh), PREVIOUS_CLOSE (stale or missing
    snapshot, daily regime named) or NONE (neither known)."""
    max_age = float(cfg.get("max_age_minutes", DEFAULTS["max_age_minutes"]))
    as_of = _parse((snapshot or {}).get("as_of"))
    age = round((now - as_of).total_seconds() / 60.0, 1) if as_of is not None else None
    canonical = (snapshot or {}).get("canonical")
    fresh = (snapshot is not None and age is not None and -1.0 <= age <= max_age
             and canonical in TREND_DIRECTION)
    out = {"native": (snapshot or {}).get("native"), "canonical": canonical, "qualifier": (snapshot or {}).get("qualifier"),
           "confidence": (snapshot or {}).get("confidence"), "as_of": (snapshot or {}).get("as_of"),
           "age_minutes": age, "max_age_minutes": max_age, "stale": not fresh, "source": "live regime snapshot (NIFTY 5m)"}
    if fresh:
        out.update(basis=CURRENT, trend=canonical, direction=TREND_DIRECTION[canonical])
        return out
    why = ("no live regime snapshot" if snapshot is None else
           f"live regime {out['native'] or '?'} has no trend in the backtest vocabulary" if canonical not in TREND_DIRECTION
           else f"live regime snapshot is {age:g} min old (limit {max_age:g})" if age is not None
           else "live regime snapshot has no capture time")
    trend = (previous_close or {}).get("market_trend")
    if trend in TREND_DIRECTION:
        out.update(basis=PREVIOUS_CLOSE, trend=trend, direction=TREND_DIRECTION[trend], stale_reason=why,
                   previous_session=(previous_close or {}).get("session"))
    else:
        out.update(basis=NONE, trend=None, direction=None, stale_reason=why)
    return out


def alignment(kind: str | None, side: str | None, contract: dict | None, regime: dict) -> str:
    """The idea's direction against ``regime`` (from :func:`current`): AGAINST / WITH / NEUTRAL (range) / UNKNOWN."""
    dirn, trend = direction(kind, side, contract), regime.get("direction")
    if dirn is None or trend is None:
        return UNKNOWN
    if trend == 0:
        return NEUTRAL
    return WITH if dirn == trend else AGAINST


def label(kind: str | None, side: str | None, contract: dict | None, regime: dict, align: str) -> str:
    """Plain text: 'AGAINST the market now: NIFTY BREAKDOWN_FORMING (TREND_DOWN) at 14:54, 3 min old; this idea is
    bullish.'"""
    dirn = direction(kind, side, contract)
    when = _parse(regime.get("as_of"))
    hhmm = when.astimezone(_ist()).strftime("%H:%M") if when else "?"
    if regime.get("basis") == CURRENT:
        what = (f"NIFTY {regime.get('native')} ({regime.get('trend')}) at {hhmm}, "
                f"{regime.get('age_minutes'):g} min old")
    elif regime.get("basis") == PREVIOUS_CLOSE:
        what = (f"current regime unknown ({regime.get('stale_reason')}); previous close "
                f"{regime.get('previous_session') or ''} {regime.get('trend')}".replace("  ", " "))
    else:
        return f"Market regime now: unknown ({regime.get('stale_reason')})."
    head = {AGAINST: "AGAINST the market", WITH: "With the market", NEUTRAL: "Market in a range",
            UNKNOWN: "Market regime"}[align]
    tail = f"; this idea is {WORD[dirn]}" if dirn in WORD else ""
    return f"{head} {'now' if regime.get('basis') == CURRENT else '(stale)'}: {what}{tail}."


def _ist():
    from orchestrator.ideas.series import IST
    return IST


def assess(kind: str | None, side: str | None, contract: dict | None, snapshot: dict | None, now: datetime,
           cfg: dict, previous_close: dict | None = None) -> dict:
    """The evidence block an entry event carries: the regime judged against, the alignment, the label and whether
    the (default-off) hold applies. ``held`` only when hold_against is on, the regime is CURRENT and the idea is
    AGAINST it."""
    regime = current(snapshot, now, cfg, previous_close)
    align = alignment(kind, side, contract, regime)
    held = bool(cfg.get("hold_against")) and regime.get("basis") == CURRENT and align == AGAINST
    return {"regime": regime, "alignment": align, "label": label(kind, side, contract, regime, align),
            "hold_against": bool(cfg.get("hold_against")), "held": held}
