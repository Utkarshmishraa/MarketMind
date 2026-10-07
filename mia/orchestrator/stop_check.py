"""T-400.6 stop distance against volatility. Pure, ADVISORY (a FACT line with an amber label; never a gate).

Design docs/designs/T-400-risk-and-sizing.md 5.7, corrected by review M2 and should-fix 7: the units are never mixed.

* Path (a) UNDERLYING: the distance from the entry level to the underlying invalidation, in underlying points, divided
  by the UNDERLYING's ATR(14, Wilder) on the setup's own timeframe; TOO_WIDE compares the same distance with the
  underlying's DAILY ATR (intraday cards, D-001).
* Path (b) PREMIUM: the premium stop distance |E - S| in premium points divided by the ATR of that contract's PREMIUM
  bars on the same timeframe. Path (b) has no daily test (a premium's daily ATR is not stable).

The setup timeframe must come from the card (`setup_timeframe`) or its family (config/risk_budget.yaml
stop_check.setup_timeframe_by_family); it is never defaulted. A missing ATR or timeframe gives UNAVAILABLE. From the
start of the index's frozen window (config/session_schedule.yaml INDEX frozen, 15:15 in the CAS era) the index spot
does not move (RV-003): index-based path (a) checks are UNAVAILABLE.

The 1 x ATR threshold is a CONVENTION, not fitted (ATR says what an average bar's range is; it does not say that a
stop inside it is noise); tune only through T-187 evidence.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

INDEX_UNDERLYINGS = frozenset({"NIFTY", "NIFTY 50", "BANKNIFTY", "NIFTY BANK", "FINNIFTY", "MIDCPNIFTY", "SENSEX"})
CONVENTION = "convention (1 x ATR), not fitted; tune through T-187"


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def setup_timeframe(card: dict, cfg: dict) -> str | None:
    """The card's own `setup_timeframe`, else its family's from config; None when neither is known (never 15m)."""
    tf = card.get("setup_timeframe")
    if isinstance(tf, str) and tf.strip():
        return tf.strip()
    mapping = ((cfg.get("stop_check") or {}).get("setup_timeframe_by_family") or {})
    fam = str(card.get("family") or "").upper()
    value = mapping.get(fam)
    return str(value) if value else None


def index_frozen(underlying: str | None, now: datetime | None) -> bool:
    """True inside the index's frozen window (closing auction) for an index underlying, from the session schedule."""
    if now is None or str(underlying or "").upper() not in INDEX_UNDERLYINGS:
        return False
    try:
        import market_schedule
        from datetime import timedelta, timezone
        ist = now.astimezone(timezone(timedelta(hours=5, minutes=30)))
        window = market_schedule.load().window(ist.date(), "INDEX", "frozen")
    except Exception:  # noqa: BLE001 - an unreadable schedule cannot prove the spot is live
        return True
    if not window:
        return False
    return window[0] <= ist.time().replace(tzinfo=None) < window[1]


def check(*, path: str, distance: float | None, atr_setup: float | None, timeframe: str | None,
          atr_daily: float | None = None, intraday: bool = True, underlying: str | None = None,
          now: datetime | None = None, cfg: dict | None = None) -> dict:
    """The stop_check block. ``path`` 'UNDERLYING' (a) or 'PREMIUM' (b). Labels: OK | TOO_TIGHT | TOO_WIDE | UNAVAILABLE."""
    sc = (cfg or {}).get("stop_check") or {}
    k = _num(sc.get("atr_multiple"))
    kd = _num(sc.get("daily_atr_multiple"))
    out: dict[str, Any] = {"path": path, "timeframe": timeframe, "distance": _num(distance),
                           "unit": "underlying points" if path == "UNDERLYING" else "premium points",
                           "atr_setup": _num(atr_setup), "atr_daily": _num(atr_daily) if path == "UNDERLYING" else None,
                           "stop_atr_setup": None, "stop_atr_daily": None, "label": "UNAVAILABLE", "reason": None,
                           "advisory": False, "basis": CONVENTION, "text": None}
    d = _num(distance)
    if path not in ("UNDERLYING", "PREMIUM"):
        out["reason"] = "unknown path"
        return out
    if k is None or k <= 0:
        out["reason"] = "risk_budget.yaml stop_check.atr_multiple missing"
        return out
    if not timeframe:
        out["reason"] = "the card carries no setup timeframe (never defaulted)"
        return out
    if d is None or d <= 0:
        out["reason"] = "stop distance unknown"
        return out
    if path == "UNDERLYING" and index_frozen(underlying, now):
        out["reason"] = "index spot frozen in the closing session (RV-003)"
        return out
    atr = _num(atr_setup)
    if atr is None or atr <= 0:
        out["reason"] = f"ATR(14) on {timeframe} unavailable"
        return out
    out["stop_atr_setup"] = round(d / atr, 2)
    if path == "UNDERLYING" and _num(atr_daily) and atr_daily > 0:
        out["stop_atr_daily"] = round(d / atr_daily, 2)
    label = "OK"
    if d / atr < k:
        label = "TOO_TIGHT"
    elif path == "UNDERLYING" and intraday and out["stop_atr_daily"] is not None and kd and d / atr_daily > kd:
        label = "TOO_WIDE"
    out["label"], out["advisory"] = label, label != "OK"
    unit = "pts" if path == "UNDERLYING" else "premium pts"
    daily = f" = {out['stop_atr_daily']:.2f} daily ATR" if out["stop_atr_daily"] is not None else ""
    head = f"Stop {d:g} {unit} = {out['stop_atr_setup']:.2f} ATR({timeframe}){daily}"
    if label == "TOO_TIGHT":
        out["text"] = f"{head}: TOO TIGHT, inside one average {timeframe} bar ({CONVENTION})."
    elif label == "TOO_WIDE":
        out["text"] = (f"{head}: TOO WIDE for an intraday trade; the time exit will usually decide the loss "
                       f"(a full daily ATR even late in the session; {CONVENTION}).")
    else:
        out["text"] = f"{head}: OK."
    return out


def near_level(*, path: str, level: float | None, side: int, atr_setup: float | None,
               cfg: dict | None = None) -> float | None:
    """The STOP_NEAR alert price: one ATR (setup timeframe, same units as ``level``) on the safe side of the stop.
    side +1 for a long exposure (the level is below price), -1 for a short one. None when unknown."""
    k = _num(((cfg or {}).get("stop_check") or {}).get("atr_multiple"))
    lv, atr = _num(level), _num(atr_setup)
    if k is None or lv is None or atr is None or atr <= 0 or side not in (1, -1):
        return None
    return round(lv + side * k * atr, 2)
