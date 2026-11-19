"""T-400.8 correlated and opposite positions for an entry card. Pure, FACT only (no cap applied, D-006).

Design docs/designs/T-400-risk-and-sizing.md 5.9:
* direction: long CE, short PE, long futures or long stock = +1; long PE, short CE, short futures = -1;
* rho = the correlation of daily log returns of the two underlyings over the last N completed sessions of stored Kite
  daily bars (N = risk_budget.yaml exposure.correlation_sessions, a method choice written in the output). Fewer bars
  -> rho UNAVAILABLE;
* combined_open_risk_r = (open risk of the related legs + this card's 1-lot all-in loss) / 1R.
The Tracker's positions unreadable -> UNKNOWN, never "none". Turtle-style caps on correlated units are context only.
The correlation itself is the one shared rule, shared.contracts.correlation (T-3528).
"""
from __future__ import annotations

from typing import Any

from shared.contracts import same_bet
from shared.contracts.correlation import rho
from shared.contracts.same_bet import direction
from shared.contracts.numeric import finite_number as _num


def evaluate(card: dict, positions: list[dict] | None, positions_reason: str | None, *,
             closes: dict[str, list[float]] | None, sessions: int, one_r: float | None,
             card_loss_per_lot: float | None, open_risk_by_name: dict[str, float] | None = None,
             same_bet_min_rho: float | None = None) -> dict:
    """The exposure block. ``positions`` = the user's OPEN legs (Tracker view items); ``closes`` = {underlying: closes
    aligned on the same sessions}; ``open_risk_by_name`` = {leg name: rupees at risk to its stop} (daily budget legs)."""
    out: dict[str, Any] = {"information_only": True, "label": "FACT", "status": "UNKNOWN", "related": [],
                           "combined_open_risk_r": None, "window_sessions": sessions,
                           "method": f"correlation of daily log returns, last {sessions} completed sessions of stored "
                                     "Kite daily bars (method choice); no cap applied (D-006)",
                           "reason": None, "same_bet": None}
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
        # T-3776: the same bet as this card: it leans the way you do AND it is the same underlying or a correlated one
        row["same_bet"] = bool(row["same_direction"] and (same or (same_bet_min_rho is not None and r is not None
                                                                   and r >= same_bet_min_rho)))
        row["bet_name"] = same_bet.bet_name(u, p.get("kind"), p.get("option_type"))
        related.append(row)
        if _num(risk) is None:
            unknown.append(name)
        else:
            total += risk
    out["status"] = "NONE" if not related else "RELATED"
    out["related"] = related
    out["same_bet"] = same_bet.words([{"name": r["bet_name"], "source": "position"} for r in related if r["same_bet"]]) or None
    if related:
        if unknown or _num(card_loss_per_lot) is None or not (_num(one_r) and one_r > 0):
            out["reason"] = ("combined risk UNAVAILABLE: " + ("open risk unknown on " + ", ".join(unknown) if unknown
                             else "this card's 1-lot all-in loss or 1R unknown"))
        else:
            out["combined_open_risk_r"] = round((total + card_loss_per_lot) / one_r, 2)
    return out
