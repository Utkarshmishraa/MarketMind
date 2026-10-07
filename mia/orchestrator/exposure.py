"""T-400.8 correlated and opposite positions for an entry card. Pure, FACT only (no cap applied, D-006).

Design docs/designs/T-400-risk-and-sizing.md 5.9:
* direction: long CE, short PE, long futures or long stock = +1; long PE, short CE, short futures = -1;
* rho = the correlation of daily log returns of the two underlyings over the last N completed sessions of stored Kite
  daily bars (N = risk_budget.yaml exposure.correlation_sessions, a method choice written in the output). Fewer bars
  -> rho UNAVAILABLE;
* combined_open_risk_r = (open risk of the related legs + this card's 1-lot all-in loss) / 1R.
The Tracker's positions unreadable -> UNKNOWN, never "none". Turtle-style caps on correlated units are context only.
"""
from __future__ import annotations

import math
from typing import Any


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def direction(kind: str | None, option_type: str | None, side: str | None) -> int | None:
    k, o, s = str(kind or "").upper(), str(option_type or "").upper(), str(side or "").upper()
    sign = 1 if s == "BUY" else -1 if s == "SELL" else None
    if sign is None:
        return None
    if k == "OPTION":
        if o == "CE":
            return sign
        if o == "PE":
            return -sign
        return None
    if k in ("FUTURE", "EQUITY"):
        return sign
    return None


def log_returns(closes: list[float]) -> list[float]:
    vals = [c for c in (_num(x) for x in closes) if c is not None and c > 0]
    return [math.log(b / a) for a, b in zip(vals, vals[1:])]


def correlation(a: list[float], b: list[float]) -> float | None:
    n = min(len(a), len(b))
    if n < 2:
        return None
    a, b = a[-n:], b[-n:]
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return round(cov / math.sqrt(va * vb), 4)


def rho(closes_a: list[float] | None, closes_b: list[float] | None, sessions: int) -> tuple[float | None, str | None]:
    """Correlation of the last ``sessions`` daily log returns (needs sessions + 1 closes on each side, aligned by the
    caller on the same session dates). (None, reason) when there are fewer."""
    if not closes_a or not closes_b:
        return None, "stored daily bars unavailable"
    if len(closes_a) < sessions + 1 or len(closes_b) < sessions + 1:
        return None, f"fewer than {sessions} completed sessions of stored daily bars"
    ra, rb = log_returns(closes_a[-(sessions + 1):]), log_returns(closes_b[-(sessions + 1):])
    if len(ra) < sessions or len(rb) < sessions:
        return None, "a stored close is not a positive number"
    value = correlation(ra, rb)
    return (value, None) if value is not None else (None, "a series has no variation")


def evaluate(card: dict, positions: list[dict] | None, positions_reason: str | None, *,
             closes: dict[str, list[float]] | None, sessions: int, one_r: float | None,
             card_loss_per_lot: float | None, open_risk_by_name: dict[str, float] | None = None) -> dict:
    """The exposure block. ``positions`` = the user's OPEN legs (Tracker view items); ``closes`` = {underlying: closes
    aligned on the same sessions}; ``open_risk_by_name`` = {leg name: rupees at risk to its stop} (daily budget legs)."""
    out: dict[str, Any] = {"information_only": True, "label": "FACT", "status": "UNKNOWN", "related": [],
                           "combined_open_risk_r": None, "window_sessions": sessions,
                           "method": f"correlation of daily log returns, last {sessions} completed sessions of stored "
                                     "Kite daily bars (method choice); no cap applied (D-006)",
                           "reason": None}
    if positions is None:
        out["reason"] = positions_reason or "your positions could not be read"
        return out
    mine = direction(card.get("kind"), card.get("option_type"), card.get("side") or "BUY")
    underlying = str(card.get("underlying") or "").upper()
    related, total, unknown = [], 0.0, []
    for p in positions:
        if not isinstance(p, dict):
            continue
        u = str(p.get("underlying") or "").upper()
        if not u:
            continue
        d = direction(p.get("kind"), p.get("option_type"), p.get("side"))
        same = u == underlying
        if same:
            r, why = 1.0, None
        else:
            r, why = rho((closes or {}).get(underlying), (closes or {}).get(u), sessions)
        name = p.get("name") or p.get("tradingsymbol") or u
        risk = (open_risk_by_name or {}).get(name)
        row = {"name": name, "underlying": u, "same_underlying": same, "direction": d,
               "same_direction": None if d is None or mine is None else d == mine, "rho": r, "rho_reason": why,
               "open_risk": _num(risk)}
        related.append(row)
        if _num(risk) is None:
            unknown.append(name)
        else:
            total += risk
    out["status"] = "NONE" if not related else "RELATED"
    out["related"] = related
    if related:
        if unknown or _num(card_loss_per_lot) is None or not (_num(one_r) and one_r > 0):
            out["reason"] = ("combined risk UNAVAILABLE: " + ("open risk unknown on " + ", ".join(unknown) if unknown
                             else "this card's 1-lot all-in loss or 1R unknown"))
        else:
            out["combined_open_risk_r"] = round((total + card_loss_per_lot) / one_r, 2)
    return out
