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
not executed yet, so it is MODELLED from costs.yaml (option_charges: options `one_order`, futures and cash equity
`tariff_charges`, T-3357; same formula and rounding as the fills) plus the labelled slippage. Any unknown input (charges, a stop, a quantity) makes the figure UNAVAILABLE, never 0.
"""
from __future__ import annotations

from typing import Any

import option_charges
from shared.contracts.numeric import finite_number as _num

# T-882 / T-887: no personal daily budget exists, so the served /risk-day label states facts only
# (guard: test_t887_served_labels.py)
LABEL = ("Day's realised result and open risk at the current stops (information only, D-006); nothing is blocked and "
         "no order is placed")


# ── modelled charges for a not-yet-executed order (option buying tariff, costs.yaml) ────────────────────────────
BSE_PREFIXES = option_charges.BSE_PREFIXES   # BSE-only index derivatives (SENSEX 50 included): exchange BFO


def side_charges(price: float, quantity: float, costs: dict | None, side: str, exchange: str | None = None,
                 symbol: str | None = None) -> float | None:
    """Charges of ONE option order of ``quantity`` at ``price`` on ``side`` (BUY: stamp; SELL: STT), rupees, from the
    one charges formula ``option_charges.one_order`` (T-955: exchange-aware, contract-note rounding, None when a rate
    is missing or the exchange is unknown; never 0, never the NSE rate by default)."""
    if not costs or _num(price) is None or _num(quantity) is None:
        return None
    return option_charges.one_order(price, quantity, costs, side, exchange, symbol)


def fallback_slippage(price: float, quantity: float, costs: dict | None, spread: float | None = None,
                      tick: float | None = None, symbol: str | None = None) -> float | None:
    """Exit slippage for one side (option_charges.slippage_per_unit, T-1614: never less than one tick of the contract,
    ``tick`` = its own tick_size when known). None when the costs block is missing."""
    if _num(quantity) is None:
        return None
    per_unit = option_charges.slippage_per_unit(price, spread, costs, tick, symbol)
    return None if per_unit is None else round(per_unit * quantity, 2)


NO_OVERRUN_IN_PROFIT = "; a stop in profit adds no overrun (the leg's initial risk is not known here)"


def option_stop_slippage(stop: float, avg: float, side: int, quantity: float, costs: dict | None,
                         symbol: str | None) -> tuple[float | None, str | None]:
    """T-3369 (board review 12 Nov 2026: "loss at stop is a best case"): (exit slippage, its basis) of an option leg
    closed at its stop: option_charges.stop_exit_per_unit, the larger of the stop's half-spread and the measured mean
    overrun (costs.yaml stop_exit, STOP_HIT, R = average entry to the stop) plus the index market-order excess. A stop
    on the profit side has no initial risk on the leg, so only the half-spread and the excess count (said in the basis).
    (None, None) when the half-spread or the overrun is unknown (UNAVAILABLE, never 0)."""
    half = option_charges.slippage_per_unit(stop, None, costs, None, symbol)
    loss_side = side * (stop - avg) < 0
    at_stop = (None if half is None else
               option_charges.stop_exit_per_unit(stop, half, abs(stop - avg) if loss_side else 0.0, costs, symbol))
    if at_stop is None or _num(quantity) is None:
        return None, None
    return round(at_stop["per_unit"] * quantity, 2), at_stop["basis"] + ("" if loss_side else NO_OVERRUN_IN_PROFIT)


# T-3357 (live 12 Nov: Room today "unknown" while NIFTY and BANKNIFTY JAN FUT were open): futures and cash-equity exits
# at the stop, priced with the one futures / equity tariff (option_charges.tariff_charges, the same formula as the fills)
FUTURE_SLIPPAGE_BASIS = ("UNCALIBRATED: one tick per unit (the least a stop fill can slip); futures stop overrun is not "
                         "measured yet")
EQUITY_SLIPPAGE_BASIS = "UNCALIBRATED: costs.yaml equity slippage_pct_per_side, at least one tick per unit"


def _tariff_exit(leg: dict, stop: float, qty: float, costs: dict | None, exit_side: str,
                 symbol: str | None) -> tuple[float | None, float | None, str | None]:
    """(exit charges, exit slippage, slippage basis) of ONE futures or cash-equity order closing ``qty`` at ``stop``.
    Charges: option_charges.tariff_charges with the leg's product and exchange (None when a rate or the venue is
    unknown). Slippage: futures one tick (``tick_size`` of the contract when known, else costs.yaml slippage floor);
    equity the block's ``slippage_pct_per_side`` of the stop value, never under one tick. Both labelled UNCALIBRATED."""
    value = stop * qty
    ch = option_charges.tariff_charges(leg.get("kind"), leg.get("product"), value if exit_side == "BUY" else 0.0,
                                       value if exit_side == "SELL" else 0.0, [value], costs, leg.get("exchange"),
                                       symbol)
    tick = option_charges.slippage_floor(costs, _num(leg.get("tick_size")))
    if tick is None:
        return (None if ch is None else ch["total"]), None, None
    if leg.get("kind") == "FUTURE":
        return (None if ch is None else ch["total"]), round(tick * qty, 2), FUTURE_SLIPPAGE_BASIS
    block = option_charges.tariff_block("EQUITY", leg.get("product"))
    pct = _num(((costs or {}).get(block) or {}).get("slippage_pct_per_side")) if block else None
    slip = None if pct is None else round(max(stop * pct / 100.0, tick) * qty, 2)
    return (None if ch is None else ch["total"]), slip, EQUITY_SLIPPAGE_BASIS


def leg_at_stop(leg: dict, costs: dict | None, settled: bool = False) -> dict:
    """{pnl_at_stop, gross_at_stop, exit_charges, exit_slippage, entry_charges, reason} for one OPEN leg (see the module
    formula). T-2050 (live 29 Oct, RELIANCE NOV 1200 CE: "If the price falls to core rule stop 38.15, the loss is not
    known" while its ladder showed +6,000 there): ``gross_at_stop`` = side x (stop - avg_entry) x open_qty, before
    charges, for any segment and either side, known whenever the stop, entry, quantity and side are; ``pnl_at_stop``
    (charges and slippage included) stays None while a charge is unknown."""
    name = leg.get("name") or leg.get("tradingsymbol") or "a position"
    stop, avg, qty = _num(leg.get("current_stop")), _num(leg.get("avg_entry")), _num(leg.get("open_quantity"))
    side = 1 if leg.get("side") == "BUY" else -1 if leg.get("side") == "SELL" else None
    out = {"name": name, "pnl_at_stop": None, "gross_at_stop": None, "exit_charges": None, "exit_slippage": None,
           "entry_charges": _num(leg.get("entry_charges")), "current_stop": stop, "exit_slippage_basis": None,
           "reason": None}
    if stop is None:
        out["reason"] = f"no stop set on {name}"
        return out
    if avg is None or qty is None or qty <= 0 or side is None:
        out["reason"] = f"entry, quantity or side unknown on {name}"
        return out
    out["gross_at_stop"] = round(side * (stop - avg) * qty, 2)
    kind = leg.get("kind")
    if kind not in ("OPTION", "FUTURE", "EQUITY"):
        out["reason"] = f"exit charges at the stop are not modelled for {kind or 'this segment'} ({name})"
        return out
    if out["entry_charges"] is None:
        out["reason"] = f"entry charges unknown on {name} (fills or costs.yaml unavailable)"
        return out
    exit_side = "SELL" if side == 1 else "BUY"
    symbol = leg.get("tradingsymbol") or leg.get("name")
    if kind == "OPTION":
        out["exit_charges"] = side_charges(stop, qty, costs, exit_side, leg.get("exchange"), symbol)
        if settled:   # T-3400 settlement at the settle price: no order, so no stop overrun (the half-spread as before)
            out["exit_slippage"] = fallback_slippage(stop, qty, costs, symbol=leg.get("tradingsymbol") or name)
        else:         # T-3369: an exit at the stop is the measured stop exit
            out["exit_slippage"], out["exit_slippage_basis"] = option_stop_slippage(
                stop, avg, side, qty, costs, leg.get("tradingsymbol") or name)
    else:
        out["exit_charges"], out["exit_slippage"], out["exit_slippage_basis"] = _tariff_exit(
            leg, stop, qty, costs, exit_side, symbol)
    if out["exit_charges"] is None or out["exit_slippage"] is None:
        out["reason"] = f"exit charges or slippage at the stop unknown on {name} (costs.yaml rates or exchange)"
        return out
    out["pnl_at_stop"] = round(side * (stop - avg) * qty - out["entry_charges"] - out["exit_charges"]
                               - out["exit_slippage"], 2)
    return out


HEDGE_BASIS = ("a protective hedge (a long future or stock with a long put, a short one with a long call) counts once, at "
               "the pair's loss at its stop as Trades shows it (trades.hedges: the base legs at their stops, each option at "
               "its intrinsic value there, gross of charges); open_risk_per_leg is the leg-by-leg sum, for reference")
DAY_FACTS_LABEL = ("Day facts: realised net today and the open risk at the current stops (information only; nothing is "
                   "blocked and no order is placed)")


def day_facts(legs: list[dict] | None, costs: dict | None, legs_reason: str | None = None) -> dict:
    """T-887 (owner 16 Oct 2026: no personal rules): the day's FACTS only, with no personal daily budget, 1R or
    remaining: realised_net (closed legs and partial exits, after actual charges), open_risk (each open leg from its
    average entry to its current stop, all charges and exit slippage, clipped at 0) and used = the worst-case day loss.
    ``legs`` = today's legs from the Tracker (`/api/trades/personal/positions?status=all` item `risk_inputs`), each
    {status, side, kind, name, realised_gross, charges (closed), partial_exit_charges, entry_charges, avg_entry,
    open_quantity, current_stop}. None = the Tracker could not be read (``legs_reason``). Unknown -> None + reason."""
    out: dict[str, Any] = {"label": DAY_FACTS_LABEL, "enforcement": "INFORMATION", "blocking": False,
                           "realised_net": None, "open_risk": None, "open_risk_at_least": None, "open_risk_unknown": [],
                           "used": None, "legs": [], "unavailable": {},
                           "method": "review M1: open legs from the average entry to the current stop, all charges; "
                                     "a leg's locked profit is not counted as risk (each open leg clipped at 0)",
                           "slippage_basis": "options: the measured stop exit (option_charges.stop_exit_per_unit: "
                                             "half-spread or the mean stop overrun, plus the index market-order "
                                             "excess; UNCALIBRATED); "
                                             "futures and equity: UNCALIBRATED (each leg's exit_slippage_basis)"}
    if legs is None:
        out["unavailable"]["used"] = legs_reason or "your tracked trades could not be read"
        return out
    # T-3357: realised problems (closed legs, partial exits) hide realised_net; an open leg's unknown risk at its stop
    # hides only open_risk / used, so the day's realised net stays known (live 12 Nov: realised_net None beside 2,332.98)
    realised, open_loss, open_risk, problems, risk_problems, stop_problems = 0.0, 0.0, 0.0, [], [], []
    unknown_legs: list[str] = []
    hedged: dict[str, float] = {}   # group id -> the pair's loss at its stop (each group once)
    per_leg = 0.0                   # the old leg-by-leg sum, served beside the netted figure, labelled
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
        if leg.get("expired"):
            # T-3400: a contract whose expiry day has ended (the Tracker's T-3398 `expired`) is settled at its last
            # price: no stop and no open risk (it is not listed among the open legs); the worst-case day counts its
            # loss at that settle price
            settled = leg_at_stop({**leg, "current_stop": leg.get("settle_price")}, costs, settled=True)
            if settled["pnl_at_stop"] is None:
                stop_problems.append(settled["reason"])
            else:
                open_loss += max(0.0, -settled["pnl_at_stop"])
            continue
        # owner 5 Nov 2026: the open risk is the leg's own risk at its stop since entry (the Tracker's `since_entry`
        # inputs, the same figure as its risk_now), known even while today's realised part is not; the worst-case day
        # (`used`) keeps today's basis. A leg whose stop is past its entry (locked profit) counts 0, never negative.
        since = leg.get("since_entry") if isinstance(leg.get("since_entry"), dict) else None
        at = leg_at_stop({**leg, **since}, costs) if since else leg_at_stop(leg, costs)
        out["legs"].append(at)
        if at["pnl_at_stop"] is not None:
            per_leg += max(0.0, -at["pnl_at_stop"])
        group = leg.get("hedge")
        if isinstance(group, dict) and group.get("group") and _num(group.get("at_stop")) is not None:
            # committee review 13 Nov 2026 (action 8): a protective hedge is one position. Its loss at the stop is the
            # Tracker's one pair figure (trades.hedges.group_of at_stop, the figure Trades shows), counted once for
            # the group, never each leg clipped at 0 on its own
            at["hedge_group"] = group["group"]
            hedged.setdefault(group["group"], max(0.0, -_num(group["at_stop"])))
            continue
        if at["pnl_at_stop"] is None:
            risk_problems.append(at["reason"])
            unknown_legs.append(leg.get("name") or "an open leg")
        else:
            open_risk += max(0.0, -at["pnl_at_stop"])
        day_at = leg_at_stop(leg, costs) if since else at
        if day_at["pnl_at_stop"] is None:
            stop_problems.append(day_at["reason"])
        else:
            open_loss += max(0.0, -day_at["pnl_at_stop"])
    if hedged:
        open_risk += sum(hedged.values())
        open_loss += sum(hedged.values())
        out["hedges_netted"] = {"groups": sorted(hedged), "open_risk_per_leg": round(per_leg, 2),
                                "basis": HEDGE_BASIS}
    if risk_problems:
        out["unavailable"]["open_risk"] = "; ".join(risk_problems[:3])
        # committee review 13 Nov 2026 (action 2): never a blank: the legs whose loss is known add up to a floor,
        # and the legs that cannot be measured are named beside it (the total is at least this, never this)
        out["open_risk_at_least"] = round(open_risk, 2)
        out["open_risk_unknown"] = unknown_legs
    else:
        out["open_risk"] = round(open_risk, 2)
    if problems:
        out["unavailable"]["realised_net"] = "; ".join(problems[:3])
        out["unavailable"]["used"] = "; ".join((problems + stop_problems)[:3])
        return out
    out["realised_net"] = round(realised, 2)
    if stop_problems:
        out["unavailable"]["used"] = "; ".join(stop_problems[:3])
        return out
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
