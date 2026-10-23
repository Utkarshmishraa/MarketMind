"""T-323 / T-400 capital-based risk budget and sizing: computed, DISPLAYED numbers. Decision support only.

Nothing here enforces anything (D-006: personal limits are advisory). Nothing places, sizes or routes an order, and no
stop is ever tightened to make a lot fit (R-083): a lot that does not fit at the technical stop is DOES_NOT_FIT.

T-400 (design docs/designs/T-400-risk-and-sizing.md, review docs/reviews/2026-10/T-400-risk-review.md):
* T-882 / T-924: there is no personal risk percent, daily budget, capital cap or 1R any more; the capital base is read
  from Kite's start-of-day cash (orchestrator/capital_snapshot.py) and shown as a fact. A missing input makes its output
  UNAVAILABLE with the reason, never an invented fallback.
* Lots that fit = the minimum of every constraint that applies (option buy: risk, cash, capital; futures or short:
  risk, margin, capital). It FAILS CLOSED (review M3): one unknown constraint makes `lots_that_fit` UNAVAILABLE; the
  known part is shown only as "at most N by ...", never as "fits N". Unknown costs or slippage make the all-in loss
  UNAVAILABLE, never gross + 0.
* "R" is the trade's own risk at its stop (no personal budget unit exists, T-882).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import yaml

import option_charges

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "risk_budget.yaml"
COSTS_PATH = Path(__file__).resolve().parents[1] / "config" / "costs.yaml"
INSTRUMENTS_PATH = Path(__file__).resolve().parents[1] / "config" / "instruments.yaml"
# T-882 / T-887: no personal settings exist, so the served label states facts only (guard: test_t887_served_labels.py)
LABEL = "SIZING FACTS - account facts from your Kite margins and the contract; information only, not an approved limit"
DECIDES = "nothing: personal limits are advisory (D-006); this block is information only"


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _load(path: Path) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def load_config(path: Path | None = None) -> dict:
    block = _load(path or CONFIG_PATH).get("risk_budget")
    return block if isinstance(block, dict) else {}


def load_costs() -> dict:
    return _load(COSTS_PATH)


_FREEZE_CACHE: dict = {}
FREEZE_SOURCE = "NSE/FAOP/76693 (index limits from 5 Oct 2026); NSE/FAOP/73928 ch. 1.9 (larger orders are rejected)"
STOCK_FREEZE_RULE = ("the lesser of 1 % of the MWPL or about Rs 2.5 crore of value (NSE/FAOP/73928 ch. 1.9); it "
                     "needs the day's MWPL, so it is not computed here")


def load_freeze_limits(path: Path | None = None) -> dict:
    """T-1544: instruments.yaml freeze_quantity.index_units ({underlying: units}); {} when unreadable. Cached per file
    modification time (one parse per file change, not per card)."""
    p = Path(path or INSTRUMENTS_PATH)
    try:
        stamp = p.stat().st_mtime_ns
    except OSError:
        return {}
    hit = _FREEZE_CACHE.get(str(p))
    if hit and hit[0] == stamp:
        return hit[1]
    block = _load(p).get("freeze_quantity")
    units = (block or {}).get("index_units") if isinstance(block, dict) else None
    limits = {str(k).upper(): int(v) for k, v in (units or {}).items()
              if isinstance(v, int) and not isinstance(v, bool) and v > 0}
    _FREEZE_CACHE[str(p)] = (stamp, limits)
    return limits


def freeze_quantity_fact(underlying: str | None, lot_size: int | None, cash_lots: int | None,
                         limits: dict | None = None) -> dict:
    """T-1544: the exchange quantity freeze limit as a FACT next to the lots the cash covers. Decision support only:
    it never gates, sizes or splits anything (an index order above the limit is rejected by the exchange)."""
    limits = load_freeze_limits() if limits is None else limits
    name = str(underlying or "").upper() or None
    limit = limits.get(name) if name else None
    lot = lot_size if isinstance(lot_size, int) and not isinstance(lot_size, bool) and lot_size > 0 else None
    lots = cash_lots if isinstance(cash_lots, int) and not isinstance(cash_lots, bool) and cash_lots >= 0 else None
    out = {"underlying": name, "limit_units": limit, "cash_covered_units": None, "above_limit": None,
           "text": None, "source": FREEZE_SOURCE, "enforced": False}
    if limit is None:
        out["text"] = (f"Exchange freeze limit for {name or 'this underlying'}: not configured (stock F&O: "
                       f"{STOCK_FREEZE_RULE}).")
        return out
    if lot is None or lots is None:
        out["text"] = (f"Exchange freeze limit for {name}: {limit:,} units per order; the units the cash covers are "
                       "unknown.")
        return out
    units = lots * lot
    out["cash_covered_units"] = units
    out["above_limit"] = units > limit
    if units > limit:
        out["text"] = (f"The {lots} lots the cash covers ({units:,} units) are above the exchange freeze limit of "
                       f"{limit:,} units for {name}: the exchange rejects a single order above it.")
    else:
        out["text"] = (f"The {lots} lots the cash covers ({units:,} units) are within the exchange freeze limit of "
                       f"{limit:,} units for {name}.")
    return out


REMOVED_REASON = ("removed (T-882): no personal rule; no SEBI / NSE / broker source sets a risk percent, daily budget "
                  "or capital cap, so sizing shows facts only")


def build_budget(cfg: dict, capital: dict | None, capital_reason: str | None = None) -> dict:
    """The GET /api/orchestrator/risk-budget body. ``capital`` = capital_snapshot.capital(...) (None: unreadable)."""
    notes: list[str] = []
    unavailable: dict[str, str] = {}
    cap = capital if isinstance(capital, dict) else {}
    base = _num(cap.get("base"))
    if base is not None and base <= 0:
        base = None
    if base is None:
        unavailable["base"] = ((cap.get("unavailable") or {}).get("base") or capital_reason
                               or "Kite margins unavailable: the capital base is unknown")
    # T-882 (owner 16 Oct: "there should be no such personal rules, this is a market standard application"): no personal
    # risk percent, daily R budget or capital-per-trade cap exists any more (no SEBI / NSE / broker source sets one), so
    # there is no 1R. Sizing shows account and contract FACTS only (risk per lot, cash per lot, lots the Kite cash allows).
    pct = k = cpct = one_r = daily = cap_rs = None
    removed = REMOVED_REASON
    for key in ("risk_pct", "daily_limit_r", "max_capital_per_trade_pct", "one_r", "daily_budget_rupees",
                "max_capital_per_trade_rupees"):
        unavailable[key] = removed
    confirmed = False
    notes.extend(cap.get("notes") or [])
    notes.append("Facts only (T-882): no personal risk percent, daily budget or capital cap; nothing is blocked.")
    if _num(cap.get("live_cash")) is None:
        unavailable["live_cash"] = ((cap.get("unavailable") or {}).get("live_cash") or capital_reason
                                    or "Kite live cash unknown")
    return {"label": LABEL, "enforced": False, "confirmed": confirmed,
            "capital": {k2: cap.get(k2) for k2 in ("base", "source", "as_of", "kite_fetched_at", "opening_balance",
                                                    "collateral", "collateral_relation", "cap_rupees", "cap_binds",
                                                    "live_cash", "live_cash_as_of")} if cap else None,
            "equity": base, "equity_source": cap.get("source") or "UNKNOWN", "equity_as_of": cap.get("as_of"),
            "live_cash": _num(cap.get("live_cash")),
            "risk_pct": pct, "one_r": one_r,
            "daily_limit_r": k, "daily_budget_rupees": daily,
            "daily_budget_pct_of_base": round(100.0 * daily / base, 2) if daily is not None and base else None,
            "max_capital_per_trade_pct": cpct, "max_capital_per_trade_rupees": cap_rs,
            "recommended": {}, "your_setting": {},   # T-882: no personal settings
            "unavailable": unavailable, "notes": notes}


# -- modelled charges and slippage (option buying, costs.yaml; unrounded parts, total rounded to paise) -------------

def round_trip_costs(entry: float, exit_price: float, quantity: int, costs: dict, exchange: str | None = None,
                     symbol: str | None = None) -> float | None:
    """Option-buying round-trip charges in rupees: the one formula ``option_charges.round_trip`` (T-955; BSE rate for
    BFO/SENSEX, None when a rate is missing or the exchange is unknown)."""
    return option_charges.round_trip(entry, exit_price, quantity, costs, exchange, symbol)


def buy_charges(entry: float, quantity: int, costs: dict, exchange: str | None = None,
                symbol: str | None = None) -> float | None:
    from orchestrator.daily_budget import side_charges
    return side_charges(entry, quantity, costs, "BUY", exchange, symbol)


def slippage(entry: float, exit_price: float, quantity: int, costs: dict,
             spread: float | None = None) -> float | None:
    """Both sides: half the live spread per side when quoted, else the labelled costs.yaml fallback (UNCALIBRATED),
    never less than one tick. None when the block is missing (never 0)."""
    s = costs.get("slippage") if isinstance(costs.get("slippage"), dict) else {}
    pct, tick = _num(s.get("fallback_pct_of_premium_per_side")), _num(s.get("min_rupees_per_unit_per_side"))
    if tick is None:
        return None
    if _num(spread) is not None and spread >= 0 and s.get("use_half_spread_when_quoted", True):
        return round(2 * max(spread / 2.0, tick) * quantity, 2)
    if pct is None:
        return None
    return round(sum(max(p * pct / 100, tick) for p in (entry, exit_price)) * quantity, 2)


def wilson_lower(p: float, n: int, z: float) -> float | None:
    if not (0 <= p <= 1) or n <= 0:
        return None
    d = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - margin) / d)


def required_reward_risk(p_lb: float | None) -> float | None:
    """Reward:risk at which a hit rate of p_lb breaks even: p = 1/(1+RR) -> RR = 1/p - 1. None without a hit rate."""
    return round(1 / p_lb - 1, 4) if p_lb and p_lb > 0 else None


def kelly(p_lb: float | None, reward_risk: float | None, fraction: float = 1.0) -> float | None:
    """f* = p - (1-p)/b, floored at 0 (a non-positive edge means size zero). None when an input is missing."""
    if p_lb is None or not reward_risk or reward_risk <= 0:
        return None
    return round(max(0.0, p_lb - (1 - p_lb) / reward_risk) * fraction, 4)


def basis_target(entry: float, targets: list[float], basis: str) -> tuple[float | None, str | None, str]:
    """(target price, label, note) on the R:R basis (risk.yaml entry.rr_basis, T-349): t1, t2 (falls back to the
    highest available target) or blended (None: the break-even uses the mean of the per-target results)."""
    targets = [t for t in targets if _num(t) is not None]
    if not targets:
        return None, None, "no target"
    if basis == "t1":
        return targets[0], "T1", ""
    if basis == "t2":
        if len(targets) > 1:
            return targets[1], "T2", ""
        far = max(range(len(targets)), key=lambda i: abs(targets[i] - entry))
        return targets[far], f"T{far + 1}", f" (no T2: the highest available target, T{far + 1})"
    return None, "blended", ""


ALTERNATIVES_SOURCE = ("docs/reviews/2026-10/12-option-selection-research.md sections 2.5, 2.7, 3.1 step 5 and 3.5 "
                       "(decision order when one lot exceeds the budget); R-083")
NEVER_TIGHTEN = "never: the stop is the technical (rule) stop and is not moved closer to make a lot fit (R-083)"


def does_not_fit_alternatives(*, kind: str, side: str, stop: float | None,
                              hold_sessions: int | None = None) -> dict:
    """T-501: the ORDERED alternatives recorded when less than one lot fits. Information only (D-006): nothing here is
    priced, chosen or approved, and the stop is never tightened (R-083). Each option alternative names the checks it
    must pass on its own numbers (the option selection guide prices them); skip is always the last, valid outcome.
    Long options get: lower delta (same expiry) -> farther expiry -> debit spread -> skip. Any other kind: skip only
    (the alternatives in the research are for option buying)."""
    items: list[dict] = []
    if kind == "OPTION" and side == "BUY":
        items.append({"id": "LOWER_DELTA_SAME_EXPIRY", "what": "a lower-delta contract in the same expiry",
                      "why": "it risks less per lot at the same technical stop",
                      "must_pass": ["its own spread %", "its own volume and OI", "theta share per hour",
                                    "costs as a share of 1R", "lots that fit at the same stop"],
                      "caveat": "a delta of about 0.2 or less is mostly time value (a lottery-ticket payoff); it "
                                "needs a large, fast move", "status": "CHECK_IN_OPTION_GUIDE"})
        items.append({"id": "FARTHER_EXPIRY", "what": "a farther expiry at a similar delta",
                      "why": "lower gamma: a smaller premium move per point of the underlying, less hourly decay",
                      "must_pass": ["its own spread % and OI", "lots that fit at the same stop"],
                      "caveat": "the premium per lot is larger, so the cash per lot rises",
                      "status": "CHECK_IN_OPTION_GUIDE"})
        spread = {"id": "DEBIT_SPREAD", "what": "a vertical debit spread (defined risk)",
                  "why": "the net debit caps the loss",
                  "must_pass": ["planned hold of at least one trading session", "loss at the stop AND max loss = "
                                "debit both inside the budget", "four orders' costs"],
                  "caveat": "small intraday response (net delta about 0.05-0.3) and capped profit; suits multi-day "
                            "holds, not intraday", "status": "CHECK_IN_OPTION_GUIDE"}
        if hold_sessions is not None and hold_sessions < 1:
            spread["status"], spread["reason"] = "NOT_SUITABLE", "the planned hold is intraday (less than one session)"
        items.append(spread)
    items.append({"id": "SKIP", "what": "skip the trade", "why": "less than one lot fits at the technical stop",
                  "must_pass": [], "caveat": "skipping is a valid outcome", "status": "ALWAYS_AVAILABLE"})
    for rank, item in enumerate(items, start=1):
        item["rank"] = rank
    return {"ordered": items, "stop_used": stop, "stop_tightening": NEVER_TIGHTEN, "information_only": True,
            "decides": DECIDES, "source": ALTERNATIVES_SOURCE}


def _fits_text(fit: int | None, parts: dict, binding: list[str]) -> str:
    shown = " · ".join(f"by {k} {v}" for k, v in parts.items() if v is not None)
    return f"Lots that fit: {fit} ({shown}). Binding: {' and '.join(binding)}."


def idea_sizing(budget: dict, cfg: dict, *, entry: float | None, stop: float | None, lot_size: int | None,
                lots: float | None = None, target1: float | None = None, targets: list | None = None,
                kind: str = "OPTION", side: str = "BUY", t1_rate: float | None = None, n: int | None = None,
                hit_rate_lb: float | None = None, costs: dict | None = None, daily: dict | None = None,
                spread: float | None = None, rr_basis: str = "t1",
                modelled_risk_per_lot: float | None = None, exchange: str | None = None,
                symbol: str | None = None, hold_sessions: int | None = None) -> dict:
    """Sizing FACTS for one idea (design 5.1-5.5, review M3): the loss per lot at the TECHNICAL stop with charges and
    slippage, the lots the Kite cash covers (option buying), worst case, break-even after costs, Kelly (display only).
    Never moves the stop. T-882 / T-950: no personal 1R, daily budget or capital cap exists, so no 1R field is served
    (unit_r, one_r, one_r_available, budget, loss_per_lot_all_in_r, worst_case_r, lots_that_fit_by_risk,
    lots_that_fit_by_capital and capital_cap_rupees are gone). ``daily`` is accepted for old callers and ignored."""
    notes: list[str] = []
    unavailable: dict[str, str] = {}
    out: dict[str, Any] = {"label": LABEL, "enforced": False, "confirmed": budget.get("confirmed", False),
                           "loss_per_lot_at_stop": None, "costs_per_lot": None,
                           "slippage_per_lot": None, "slippage_basis": None, "loss_per_lot_all_in": None,
                           "modelled_risk_per_lot": _num(modelled_risk_per_lot),
                           "planned_risk_per_lot": None, "sized_on": None,
                           "lots_that_fit": None, "lots_that_fit_by_cash": None,
                           "lots_that_fit_by_margin": None, "binding": None,
                           "at_most": None, "one_lot_notional": None, "cash_per_lot": None,
                           "worst_case_per_lot": None, "fit": None,
                           "break_even_hit_rate_after_costs": None, "break_even_hit_rate_before_costs": None,
                           "break_even_target": None, "win_net_per_lot": None, "required_reward_risk": None,
                           "reward_risk_t1": None, "hit_rate_lb": None, "kelly_full": None, "kelly_fractional": None,
                           "kelly_basis": "b = win net / loss all-in (after costs)", "alternatives": None,
                           "unavailable": unavailable,
                           "text": None, "notes": notes}
    targets = [t for t in (targets if targets is not None else ([target1] if target1 is not None else []))
               if _num(t) is not None]
    # T375-F7: NaN / inf levels are truthy and unequal to everything, so they are refused explicitly (not computed)
    if (any(_num(v) is None for v in (entry, stop, lot_size))
            or not (entry and stop and lot_size and entry != stop and lot_size > 0)):
        notes.append("Entry, stop or lot size missing: sizing not computed.")
        out["fit"] = "UNAVAILABLE"
        unavailable["levels"] = "entry, stop or lot size missing"
        return out
    lot = int(lot_size)
    option_buy = kind == "OPTION" and side == "BUY"
    gross = abs(entry - stop) * lot
    out["loss_per_lot_at_stop"] = round(gross, 2)
    allow = cfg.get("allowance") if isinstance(cfg.get("allowance"), dict) else {}
    costs = costs if costs is not None else load_costs()
    all_in = None
    if kind == "OPTION":
        c = round_trip_costs(entry, stop, lot, costs, exchange, symbol) if allow.get("include_costs", True) else 0.0
        s = slippage(entry, stop, lot, costs, spread) if allow.get("include_slippage", True) else 0.0
        out["costs_per_lot"], out["slippage_per_lot"] = c, s
        out["slippage_basis"] = ("half the live spread per side" if _num(spread) is not None
                                 else "costs.yaml fallback 0.5 % per side (UNCALIBRATED)")
        if c is None:
            unavailable["costs"] = ("charges unknown (costs.yaml unreadable or incomplete, or no modelled rate for "
                                    "the contract exchange)")
        if s is None:
            unavailable["slippage"] = "slippage allowance unknown (costs.yaml slippage block)"
        if c is not None and s is not None:
            all_in = round(gross + c + s, 2)
    else:
        unavailable["costs"] = "charges and slippage are modelled for option buying only"
    out["loss_per_lot_all_in"] = all_in
    planned = all_in
    if all_in is not None and _num(modelled_risk_per_lot) is not None:
        planned = round(max(all_in, modelled_risk_per_lot), 2)
        out["sized_on"] = "the larger of the premium-stop loss and the modelled invalidation loss (IV held at entry)"
    elif all_in is not None:
        out["sized_on"] = "the premium-stop loss (the modelled invalidation loss is not computed for this card)"
    out["planned_risk_per_lot"] = planned
    # T-882: no personal risk budget (1R) constraint: lots that fit come from the account's cash (option buying) only
    parts: dict[str, int | None] = {}
    notional = entry * lot
    out["one_lot_notional"] = round(notional, 2)
    if option_buy:
        bc = buy_charges(entry, lot, costs, exchange, symbol)
        live = _num(budget.get("live_cash"))
        if bc is None:
            unavailable["cash"] = "buy charges unknown (costs.yaml)"
            parts["cash"] = None
        else:
            out["cash_per_lot"] = round(notional + bc, 2)
            out["worst_case_per_lot"] = out["cash_per_lot"]
            if live is None:
                unavailable["cash"] = (budget.get("unavailable") or {}).get("live_cash") or "Kite live cash unknown"
                parts["cash"] = None
            else:
                parts["cash"] = int(live // out["cash_per_lot"])
    else:
        unavailable["margin"] = ("futures and short options need SPAN + exposure margin; Kite's order-margin "
                                 "calculation is outside the read-only allowlist (design open question 5)")
        parts["margin"] = None
    # T-882: no personal capital-per-trade cap constraint either
    out["lots_that_fit_by_cash"] = parts.get("cash")
    out["lots_that_fit_by_margin"] = parts.get("margin")
    known = {k: v for k, v in parts.items() if v is not None}
    missing = [k for k, v in parts.items() if v is None]
    if known and min(known.values()) < 1:
        # A known zero is enough: whatever the unknown constraints say, less than one lot fits (conservative).
        low = min(known.values())
        out["binding"] = [k for k, v in known.items() if v == low]
        out["lots_that_fit"], out["fit"] = 0, "DOES_NOT_FIT"
        notes.append("Less than one lot fits by " + " and ".join(out["binding"])
                     + ": skip it, or pick a contract whose technical stop fits. The stop is never tightened.")
        out["alternatives"] = does_not_fit_alternatives(kind=kind, side=side, stop=stop,
                                                        hold_sessions=hold_sessions)   # T-501, R-083
    elif missing:
        out["fit"] = "UNAVAILABLE"
        for k in missing:
            unavailable.setdefault(k, f"{k} constraint unknown")
        candidates = dict(known)
        if out["at_most"]:   # risk known only before the daily budget: still an upper bound
            candidates[out["at_most"]["by"]] = out["at_most"]["lots"]
        if candidates:
            low = min(candidates.values())
            out["at_most"] = {"by": " and ".join(k for k, v in candidates.items() if v == low), "lots": low}
        out["text"] = ("Lots that fit: UNAVAILABLE (" + "; ".join(f"{k}: {unavailable[k]}" for k in missing) + ")"
                       + (f". At most {out['at_most']['lots']} by {out['at_most']['by']}." if out["at_most"] else ""))
    else:
        low = min(known.values())
        out["binding"] = [k for k, v in known.items() if v == low]
        out["lots_that_fit"], out["fit"] = low, "FITS"
        out["text"] = _fits_text(low, parts, out["binding"])
        if lots is not None and lots > low:
            notes.append(f"Planned {lots:g} lots exceed the {low} that fit.")
    if out["binding"] is not None:
        out["binding_text"] = " and ".join(out["binding"])
    # break-even hit rate after costs at the R:R basis target (design 5.4, should-fix 2)
    if kind == "OPTION" and all_in is not None and targets:
        tgt, label, note = basis_target(entry, targets, rr_basis)
        def win(t: float) -> float | None:
            ct = round_trip_costs(entry, t, lot, costs, exchange, symbol) if allow.get("include_costs", True) else 0.0
            st = slippage(entry, t, lot, costs, spread) if allow.get("include_slippage", True) else 0.0
            return None if ct is None or st is None else round(abs(t - entry) * lot - ct - st, 2)
        if label == "blended":
            wins = [win(t) for t in targets]
            wn = None if any(w is None for w in wins) else round(sum(wins) / len(wins), 2)
            rr = sum(abs(t - entry) for t in targets) / len(targets) / abs(entry - stop)
        else:
            wn = win(tgt) if tgt is not None else None
            rr = abs(tgt - entry) / abs(entry - stop) if tgt is not None else None
        out["break_even_target"] = (label or "") + note
        out["win_net_per_lot"] = wn
        if wn is not None and wn + all_in > 0:
            out["break_even_hit_rate_after_costs"] = round(all_in / (wn + all_in), 4)
        if rr:
            out["break_even_hit_rate_before_costs"] = round(1 / (1 + rr), 4)
    p_lb = _num(hit_rate_lb)
    if p_lb is None and _num(t1_rate) is not None and n:
        p_lb = wilson_lower(float(t1_rate), int(n), _num((cfg.get("expectancy") or {}).get("wilson_z")) or 1.96)
    rr_t1 = abs(targets[0] - entry) / abs(entry - stop) if targets else None
    out["reward_risk_t1"] = None if rr_t1 is None else round(rr_t1, 2)
    if p_lb is None:
        notes.append("No validated hit rate: required reward:risk and Kelly are not computed (no fixed number invented).")
    else:
        out["hit_rate_lb"] = round(p_lb, 4)
        out["required_reward_risk"] = required_reward_risk(p_lb)
        b = (out["win_net_per_lot"] / all_in) if out["win_net_per_lot"] is not None and all_in else None
        frac = _num((cfg.get("expectancy") or {}).get("kelly_fraction"))
        out["kelly_full"] = kelly(p_lb, b)
        out["kelly_fractional"] = kelly(p_lb, b, frac) if frac is not None else None
        if b is None:
            notes.append("Kelly not computed: the after-costs win or loss per lot is unknown.")
        elif out["kelly_full"] == 0.0:
            notes.append("Kelly is 0: the edge is not positive at this hit-rate lower bound and after-costs payoff.")
    return out


def _backtest_rate(backtest: Any) -> tuple[float | None, int | None]:
    """(T1 rate, n) of the largest development layer of a precomputed backtest block; (None, None) when unusable."""
    if not isinstance(backtest, dict) or backtest.get("status") not in {"OK", "STALE"}:
        return None, None
    best: tuple[float, int] | None = None
    for layer in (backtest.get("layers") or {}).values():
        dev = ((layer or {}).get("symbol") or {}).get("development") or {}
        rate, n = _num(dev.get("t1_rate")), dev.get("n")
        if rate is not None and isinstance(n, int) and n > 0 and (best is None or n > best[1]):
            best = (rate, n)
    return best if best else (None, None)


def item_sizing(budget: dict, cfg: dict, subject: dict, backtest: Any = None, daily: dict | None = None,
                rr_basis: str = "t1", spread: float | None = None, costs: dict | None = None) -> dict:
    """Additive, information-only `sizing` block for a pending entry card. Never raises: unknown inputs give
    UNAVAILABLE plus a reason. Option cards size in lots of the contract; equity cards in shares (lot size 1).
    T-927: ``costs`` (load_costs(), read once by a list annotation) saves the per-card costs.yaml parse."""
    kind = "OPTION" if str(subject.get("kind") or "").upper() == "OPTION" else "EQUITY"
    contract = subject.get("contract") if isinstance(subject.get("contract"), dict) else {}
    lot = _num(contract.get("lot_size")) if kind == "OPTION" else 1.0
    targets = [t for t in (subject.get("targets") or []) if _num(t) is not None]
    t_rate, n = _backtest_rate(backtest)
    try:
        out = idea_sizing(budget, cfg, entry=_num(subject.get("entry")), stop=_num(subject.get("stop")),
                          lot_size=int(lot) if lot else None, kind=kind,
                          side=str(subject.get("side") or "BUY").upper(), t1_rate=t_rate, n=n,
                          targets=targets, daily=daily, rr_basis=rr_basis, spread=spread, costs=costs,
                          exchange=contract.get("exchange") if kind == "OPTION" else None,
                          symbol=(contract.get("tradingsymbol") or contract.get("underlying")) if kind == "OPTION"
                          else None,
                          hold_sessions=hold if isinstance(hold := subject.get("hold_sessions"), int)
                          and not isinstance(hold, bool) else None)
    except Exception as exc:   # noqa: BLE001 - a display block must never break the inbox
        return {"label": LABEL, "enforced": False, "fit": "UNAVAILABLE", "lots_that_fit": None,
                "notes": [f"sizing not computed ({type(exc).__name__})"], "information_only": True, "decides": DECIDES}
    if kind == "OPTION":
        # T-1544: the exchange freeze limit as a fact beside the lots the cash covers (never a gate)
        fact = freeze_quantity_fact(contract.get("underlying") or contract.get("name"),
                                    int(lot) if lot else None, out.get("lots_that_fit_by_cash"))
        out["freeze_quantity"] = fact
        if fact["above_limit"]:
            out.setdefault("notes", []).append(fact["text"])
    if out.get("fit") == "UNAVAILABLE":
        out["reason"] = out.get("text") or (out["notes"][0] if out.get("notes") else "sizing not computed")
    out["unit"] = "lots" if kind == "OPTION" else "shares"
    out["information_only"] = True
    out["decides"] = DECIDES
    return out
