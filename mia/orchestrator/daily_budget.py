"""T-400.4 daily loss budget for the user's own trades. Pure, ADVISORY only (D-006); no "stop the day" rule (R-100).

Design docs/designs/T-400-risk-and-sizing.md section 5.6, corrected by review M1 (docs/reviews/2026-10/T-400-risk-review.md):
each open leg is measured from its AVERAGE ENTRY to its current stop, with all charges, so a loss already taken
between entry and the current price is counted:

    realised_net    = sum over closed legs of (gross - actual charges)
                      + sum over open legs of (partial-exit gross - partial-exit charges)
    pnl_at_stop     = side x (current_stop - avg_entry) x open_qty - entry charges paid - exit charges at the stop
                      - exit slippage                                       (per open leg)
    worst_day_pnl   = realised_net + sum over open legs of min(0, pnl_at_stop)
    used            = max(0, -worst_day_pnl);  remaining = daily_budget - used
    one_r_available = max(0, min(1R, remaining))

Clipping each open leg at 0 means a profit locked by a trailed stop is not spent as budget (conservative, symmetric).
Actual charges come from the fills (contract-note rounding per part, `fills_basis.charges`); the exit at the stop is
not executed yet, so it is MODELLED from costs.yaml (unrounded parts, total rounded to paise) plus the labelled
slippage fallback. Any unknown input (charges, a stop, a quantity) makes the figure UNAVAILABLE, never 0.
"""
from __future__ import annotations

from typing import Any

from orchestrator.numeric import finite_number as _num

# T-882 / T-887: no personal daily budget exists, so the served /risk-day label states facts only
# (guard: test_t887_served_labels.py)
LABEL = ("Day's realised result and open risk at the current stops (information only, D-006); nothing is blocked and "
         "no order is placed")


# ── modelled charges for a not-yet-executed order (option buying tariff, costs.yaml) ────────────────────────────
BSE_PREFIXES = ("SENSEX", "BANKEX")   # BSE-only index derivatives (SENSEX 50 included): exchange BFO


def option_txn_pct(costs: dict | None, exchange: str | None = None, symbol: str | None = None) -> float | None:
    """Exchange transaction charge (percent of premium) for an option order, chosen by exchange (T-295 follow-up).

    BFO/BSE, or no exchange given and a SENSEX/BANKEX symbol (tradingsymbol or underlying): the costs.yaml bse_fo rate,
    picked by the same helper as trade_tracker fills_basis. NFO/NSE, or no exchange and any other symbol: the NSE rate.
    Any other exchange, a missing bse_fo block or a missing NSE rate: None (UNAVAILABLE, never the NSE rate)."""
    if not costs:
        return None
    ex, sym = str(exchange or "").strip().upper(), str(symbol or "").strip().upper()
    try:
        if ex in ("BFO", "BSE") or (not ex and sym.startswith(BSE_PREFIXES)):
            try:
                from trade_tracker.fills_basis import bse_txn_pct
            except ImportError:
                return None
            return bse_txn_pct("OPTION", sym, costs)
        if ex in ("", "NFO", "NSE"):
            return float(costs["exchange"]["nse_txn_pct_of_premium"])
    except (KeyError, TypeError, ValueError):
        return None
    return None


def side_charges(price: float, quantity: float, costs: dict | None, side: str, exchange: str | None = None,
                 symbol: str | None = None) -> float | None:
    """Charges of ONE option order of ``quantity`` at ``price`` on ``side`` (BUY: stamp; SELL: STT), rupees rounded to
    paise. The exchange charge follows ``option_txn_pct`` (BSE rate for BFO/SENSEX). None when costs.yaml is
    unreadable, a rate is missing or the exchange is unknown (never 0, never the NSE rate by default)."""
    if not costs or _num(price) is None or _num(quantity) is None or price < 0 or quantity <= 0:
        return None
    txn = option_txn_pct(costs, exchange, symbol)
    if txn is None:
        return None
    try:
        value = price * quantity
        brokerage = float(costs["brokerage"]["per_executed_order_rupees"])
        exch = value * txn / 100
        ipft = value * float(costs["exchange"]["ipft_rupees_per_crore"]) / 1e7
        sebi = value * float(costs["sebi"]["turnover_fee_rupees_per_crore"]) / 1e7
        stt = value * float(costs["stt"]["sell_side_pct_of_premium"]) / 100 if side == "SELL" else 0.0
        stamp = value * float(costs["stamp_duty"]["buy_side_pct"]) / 100 if side == "BUY" else 0.0
        gst = (brokerage + exch + sebi + ipft) * float(costs["gst"]["pct"]) / 100
    except (KeyError, TypeError, ValueError):
        return None
    return round(brokerage + exch + ipft + sebi + stt + stamp + gst, 2)


def fallback_slippage(price: float, quantity: float, costs: dict | None, spread: float | None = None) -> float | None:
    """Exit slippage for one side: half the live spread when quoted, else costs.yaml's labelled fallback percent
    (UNCALIBRATED), never less than one tick. None when the costs block is missing."""
    slip = (costs or {}).get("slippage") if isinstance((costs or {}).get("slippage"), dict) else None
    if slip is None or _num(price) is None or _num(quantity) is None:
        return None
    tick, pct = _num(slip.get("min_rupees_per_unit_per_side")), _num(slip.get("fallback_pct_of_premium_per_side"))
    if tick is None:
        return None
    if _num(spread) is not None and spread >= 0 and slip.get("use_half_spread_when_quoted", True):
        per_unit = max(spread / 2.0, tick)
    elif pct is not None:
        per_unit = max(price * pct / 100.0, tick)
    else:
        return None
    return round(per_unit * quantity, 2)


def leg_at_stop(leg: dict, costs: dict | None) -> dict:
    """{pnl_at_stop, exit_charges, exit_slippage, entry_charges, reason} for one OPEN leg (see the module formula)."""
    name = leg.get("name") or leg.get("tradingsymbol") or "a position"
    stop, avg, qty = _num(leg.get("current_stop")), _num(leg.get("avg_entry")), _num(leg.get("open_quantity"))
    side = 1 if leg.get("side") == "BUY" else -1 if leg.get("side") == "SELL" else None
    out = {"name": name, "pnl_at_stop": None, "exit_charges": None, "exit_slippage": None,
           "entry_charges": _num(leg.get("entry_charges")), "current_stop": stop, "reason": None}
    if stop is None:
        out["reason"] = f"no stop set on {name}"
        return out
    if avg is None or qty is None or qty <= 0 or side is None:
        out["reason"] = f"entry, quantity or side unknown on {name}"
        return out
    if leg.get("kind") != "OPTION":
        out["reason"] = f"exit charges at the stop are modelled for options only ({name})"
        return out
    if out["entry_charges"] is None:
        out["reason"] = f"entry charges unknown on {name} (fills or costs.yaml unavailable)"
        return out
    exit_side = "SELL" if side == 1 else "BUY"
    out["exit_charges"] = side_charges(stop, qty, costs, exit_side, leg.get("exchange"),
                                       leg.get("tradingsymbol") or leg.get("name"))
    out["exit_slippage"] = fallback_slippage(stop, qty, costs)
    if out["exit_charges"] is None or out["exit_slippage"] is None:
        out["reason"] = f"exit charges or slippage at the stop unknown on {name} (costs.yaml)"
        return out
    out["pnl_at_stop"] = round(side * (stop - avg) * qty - out["entry_charges"] - out["exit_charges"]
                               - out["exit_slippage"], 2)
    return out


DAY_FACTS_LABEL = ("Day facts: realised net today and the open risk at the current stops (information only; nothing is "
                   "blocked and no order is placed)")


def day_facts(legs: list[dict] | None, costs: dict | None, legs_reason: str | None = None) -> dict:
    """T-887 (owner 16 Oct 2026: no personal rules): the day's FACTS only, with no personal daily budget, 1R or
    remaining: realised_net (closed legs and partial exits, after actual charges), open_risk (each open leg from its
    average entry to its current stop, all charges and exit slippage, clipped at 0) and used = the worst-case day loss.
    ``legs`` = today's legs from the Tracker (`/api/tracker/personal/positions?status=all` item `risk_inputs`), each
    {status, side, kind, name, realised_gross, charges (closed), partial_exit_charges, entry_charges, avg_entry,
    open_quantity, current_stop}. None = the Tracker could not be read (``legs_reason``). Unknown -> None + reason."""
    out: dict[str, Any] = {"label": DAY_FACTS_LABEL, "enforcement": "INFORMATION", "blocking": False,
                           "realised_net": None, "open_risk": None, "used": None, "legs": [], "unavailable": {},
                           "method": "review M1: open legs from the average entry to the current stop, all charges; "
                                     "a leg's locked profit is not counted as risk (each open leg clipped at 0)",
                           "slippage_basis": "costs.yaml fallback percent per side (UNCALIBRATED), labelled"}
    if legs is None:
        out["unavailable"]["used"] = legs_reason or "your tracked trades could not be read"
        return out
    realised, open_loss, problems = 0.0, 0.0, []
    for leg in legs:
        if not isinstance(leg, dict):
            continue
        gross = _num(leg.get("realised_gross"))
        if leg.get("status") == "CLOSED":
            charges = _num(leg.get("charges"))
            if gross is None:
                problems.append(f"realised P&L unknown on {leg.get('name') or 'a closed leg'} (no fills)")
            elif charges is None:
                problems.append(f"charges unknown on {leg.get('name') or 'a closed leg'}")
            elif _num(leg.get("net_today")) is not None:
                # T-620: the Tracker's per-leg contract net_today (= realised_gross - charges, one builder)
                realised += _num(leg.get("net_today"))
            else:
                realised += gross - charges
            continue
        if leg.get("status") != "OPEN":
            continue
        partial = gross
        partial_charges = _num(leg.get("partial_exit_charges"))
        if partial is None:
            problems.append(f"realised P&L unknown on {leg.get('name') or 'an open leg'} (no fills)")
        elif partial != 0 and partial_charges is None:
            problems.append(f"partial-exit charges unknown on {leg.get('name') or 'an open leg'}")
        else:
            realised += partial - (partial_charges or 0.0)
        at = leg_at_stop(leg, costs)
        out["legs"].append(at)
        if at["pnl_at_stop"] is None:
            problems.append(at["reason"])
        else:
            open_loss += max(0.0, -at["pnl_at_stop"])
    if problems:
        out["unavailable"]["used"] = "; ".join(problems[:3])
        return out
    out["realised_net"] = round(realised, 2)
    out["open_risk"] = round(open_loss, 2)
    out["used"] = round(max(0.0, -(realised - open_loss)), 2)
    return out


def compute(one_r: float | None, daily_limit_r: float | None, legs: list[dict] | None, costs: dict | None,
            legs_reason: str | None = None, base: float | None = None) -> dict:
    """The /risk-day block: day_facts() plus the budget fields of the older contract (T-400), which are None since
    T-882 because no personal 1R or daily R exists (risk_budget.build_budget). Kept for the /risk-day consumers."""
    one_r, k = _num(one_r), _num(daily_limit_r)
    facts = day_facts(legs, costs, legs_reason)
    out: dict[str, Any] = {**facts, "label": LABEL, "enforcement": "ADVISORY",
                           "daily_limit_r": k, "one_r": one_r, "daily_budget": None, "daily_budget_pct_of_base": None,
                           "remaining": None, "one_r_available": None, "used_pct": None,
                           "unavailable": dict(facts["unavailable"])}
    if one_r is None or one_r <= 0:   # T-882: no personal daily budget; realised net and open risk are still facts
        out["unavailable"]["daily_budget"] = "removed (T-882): no personal daily budget"
    elif k is None or k <= 0:
        out["unavailable"]["daily_budget"] = "daily_limit_r missing or not positive (config/risk_budget.yaml)"
    else:
        out["daily_budget"] = round(k * one_r, 2)
        if _num(base) is not None and base > 0:
            out["daily_budget_pct_of_base"] = round(100.0 * out["daily_budget"] / base, 2)
    if out["daily_budget"] is not None and out["used"] is not None:
        out["remaining"] = round(out["daily_budget"] - out["used"], 2)
        out["used_pct"] = round(100.0 * out["used"] / out["daily_budget"], 1)
        out["one_r_available"] = round(max(0.0, min(one_r, out["remaining"])), 2)
    return out
