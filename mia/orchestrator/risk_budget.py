"""T-323 / T-400 capital-based risk budget and sizing: computed, DISPLAYED numbers. Decision support only.

Nothing here enforces anything (D-006: personal limits are advisory). Nothing places, sizes or routes an order, and no
stop is ever tightened to make a lot fit (R-083): a lot that does not fit at the technical stop is DOES_NOT_FIT.

T-400 (design docs/designs/T-400-risk-and-sizing.md, review docs/reviews/2026-10/T-400-risk-review.md):
* 1R = your risk percent x the capital base, read from Kite's start-of-day cash (orchestrator/capital_snapshot.py).
  There is NO rupee ceiling (the per-trade and daily test values are removed) and no invented fallback: a missing or
  invalid setting makes its output UNAVAILABLE with the reason; a value outside the recommended range is shown AS SET
  with a warning, never clamped.
* Lots that fit = the minimum of every constraint that applies (option buy: risk, cash, capital; futures or short:
  risk, margin, capital). It FAILS CLOSED (review M3): one unknown constraint makes `lots_that_fit` UNAVAILABLE; the
  known part is shown only as "at most N by ...", never as "fits N". Unknown costs or slippage make the all-in loss
  UNAVAILABLE, never gross + 0.
* "R" on its own is always the budget unit 1R; a multiple of the trade's own risk is an "R-multiple" (should-fix 1).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "risk_budget.yaml"
COSTS_PATH = Path(__file__).resolve().parents[1] / "config" / "costs.yaml"
LABEL = "PROPOSED SIZING - computed from your Kite capital and your settings; information only, not an approved limit"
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


def _pct(value: float) -> str:
    return f"{value:g} %"


def _range_text(rng: Any, unit: str) -> str | None:
    if isinstance(rng, (list, tuple)) and len(rng) == 2 and all(_num(x) is not None for x in rng):
        return f"{rng[0]:g}-{rng[1]:g}{unit}"
    return None


def _recommended(cfg: dict, key: str) -> dict:
    rec = (cfg.get("recommended") or {}).get(key) if isinstance(cfg.get("recommended"), dict) else None
    return rec if isinstance(rec, dict) else {}


def your_setting(cfg: dict, key: str, value: float | None, unit: str) -> str:
    """'your setting: 2 % (recommended 0.5-1 %, sources L2 L3)' - the one wording every page shows (design 8)."""
    rec = _recommended(cfg, key)
    rng = _range_text(rec.get("range"), unit)
    sources = " ".join(str(s) for s in rec.get("sources") or [])
    shown = "not set" if value is None else f"{value:g}{unit}"
    if rng:
        return f"your setting: {shown} (recommended {rng}{', sources ' + sources if sources else ''})"
    note = rec.get("note")
    return f"your setting: {shown}" + (f" ({note})" if note else "")


def _outside(cfg: dict, key: str, value: float | None) -> bool:
    rng = _recommended(cfg, key).get("range")
    if value is None or not (isinstance(rng, (list, tuple)) and len(rng) == 2):
        return False
    lo, hi = _num(rng[0]), _num(rng[1])
    return lo is not None and hi is not None and not lo <= value <= hi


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
    pct = _num(cfg.get("risk_pct"))
    if pct is None or pct <= 0:
        unavailable["risk_pct"] = "risk_pct missing or not a positive number in config/risk_budget.yaml"
        pct = None
    k = _num(cfg.get("daily_limit_r"))
    if k is None or k <= 0:
        unavailable["daily_limit_r"] = "daily_limit_r missing or not a positive number in config/risk_budget.yaml"
        k = None
    cpct = _num(cfg.get("max_capital_per_trade_pct"))
    if cpct is None or cpct <= 0:
        unavailable["max_capital_per_trade_pct"] = ("max_capital_per_trade_pct missing or not a positive number in "
                                                    "config/risk_budget.yaml")
        cpct = None
    for key, value in (("risk_pct", pct), ("daily_limit_r", k)):
        if _outside(cfg, key, value):
            notes.append(f"{key} {value:g} is outside the recommended range (shown as you set it, not clamped).")
    one_r = round(base * pct / 100.0, 2) if base is not None and pct is not None else None
    if one_r is None:
        unavailable["one_r"] = unavailable.get("base") or unavailable.get("risk_pct") or "1R cannot be computed"
    daily = round(one_r * k, 2) if one_r is not None and k is not None else None
    if daily is None:
        unavailable["daily_budget_rupees"] = unavailable.get("one_r") or unavailable.get("daily_limit_r") or "unknown"
    cap_rs = round(base * cpct / 100.0, 2) if base is not None and cpct is not None else None
    if cap_rs is None:
        unavailable["max_capital_per_trade_rupees"] = (unavailable.get("base")
                                                       or unavailable.get("max_capital_per_trade_pct") or "unknown")
    confirmed = cfg.get("confirmed_by_user") is True
    if not confirmed:
        notes.append("Risk percent NOT confirmed by the user: shown for review only (risk_budget.confirmed_by_user).")
    notes.extend(cap.get("notes") or [])
    notes.append("Personal limits are ADVISORY (D-006): nothing is blocked; there is no rupee ceiling.")
    if _num(cap.get("live_cash")) is None:
        unavailable["live_cash"] = ((cap.get("unavailable") or {}).get("live_cash") or capital_reason
                                    or "Kite live cash unknown")
    rec_daily_pct = _num(_recommended(cfg, "daily_budget_pct_of_base").get("value"))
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
            "recommended": {"risk_pct": _recommended(cfg, "risk_pct"), "daily_limit_r": _recommended(cfg, "daily_limit_r"),
                            "daily_budget_pct_of_base": _recommended(cfg, "daily_budget_pct_of_base"),
                            "max_capital_per_trade_pct": _recommended(cfg, "max_capital_per_trade_pct")},
            "your_setting": {"risk_pct": your_setting(cfg, "risk_pct", pct, " %"),
                             "daily_limit_r": your_setting(cfg, "daily_limit_r", k, " R"),
                             "max_capital_per_trade_pct": your_setting(cfg, "max_capital_per_trade_pct", cpct, " %"),
                             "daily_budget_pct_of_base": (f"{round(100.0 * daily / base, 2):g} % of the base"
                                                          + (f" (L13 calls {rec_daily_pct:g} % common)" if rec_daily_pct else "")
                                                          if daily is not None and base else None)},
            "unavailable": unavailable, "notes": notes}


# -- modelled charges and slippage (option buying, costs.yaml; unrounded parts, total rounded to paise) -------------

def round_trip_costs(entry: float, exit_price: float, quantity: int, costs: dict, exchange: str | None = None,
                     symbol: str | None = None) -> float | None:
    """Option-buying round-trip charges in rupees (brokerage, STT on sell, exchange, SEBI, stamp on buy, GST).
    The exchange charge follows daily_budget.option_txn_pct (BSE rate for BFO/SENSEX; unknown exchange -> None)."""
    from orchestrator.daily_budget import option_txn_pct
    txn = option_txn_pct(costs, exchange, symbol)
    if txn is None:
        return None
    try:
        buy, sell = entry * quantity, exit_price * quantity
        brokerage = costs["brokerage"]["per_executed_order_rupees"] * costs["brokerage"]["orders_per_round_trip"]
        exch = (buy + sell) * txn / 100
        ipft = (buy + sell) * costs["exchange"]["ipft_rupees_per_crore"] / 1e7
        sebi = (buy + sell) * costs["sebi"]["turnover_fee_rupees_per_crore"] / 1e7
        stt = sell * costs["stt"]["sell_side_pct_of_premium"] / 100
        stamp = buy * costs["stamp_duty"]["buy_side_pct"] / 100
        gst = (brokerage + exch + sebi + ipft) * costs["gst"]["pct"] / 100
        return round(brokerage + exch + ipft + sebi + stt + stamp + gst, 2)
    except (KeyError, TypeError):
        return None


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
    """Sizing block for one idea (design 5.1-5.5, review M3): lots that fit 1R available at the TECHNICAL stop, the
    cash and the capital cap; worst case; break-even after costs; Kelly (display only). Never moves the stop.
    ``daily`` = daily_budget.compute(...) (None: not computed -> 1R available UNAVAILABLE)."""
    notes: list[str] = []
    unavailable: dict[str, str] = {}
    one_r = _num(budget.get("one_r"))
    out: dict[str, Any] = {"label": LABEL, "enforced": False, "confirmed": budget.get("confirmed", False),
                           "unit_r": "1R (budget unit)", "one_r": one_r, "one_r_available": None,
                           "budget": None, "loss_per_lot_at_stop": None, "costs_per_lot": None,
                           "slippage_per_lot": None, "slippage_basis": None, "loss_per_lot_all_in": None,
                           "loss_per_lot_all_in_r": None, "modelled_risk_per_lot": _num(modelled_risk_per_lot),
                           "planned_risk_per_lot": None, "sized_on": None,
                           "lots_that_fit": None, "lots_that_fit_by_risk": None, "lots_that_fit_by_cash": None,
                           "lots_that_fit_by_capital": None, "lots_that_fit_by_margin": None, "binding": None,
                           "at_most": None, "one_lot_notional": None, "cash_per_lot": None,
                           "capital_cap_rupees": budget.get("max_capital_per_trade_rupees"),
                           "worst_case_per_lot": None, "worst_case_r": None, "fit": None,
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
    if one_r is not None and all_in is not None:
        out["loss_per_lot_all_in_r"] = round(all_in / one_r, 2)
    # 1R available = min(1R, daily remaining), floored at 0 (design 5.6)
    if one_r is None:
        unavailable["one_r"] = (budget.get("unavailable") or {}).get("one_r") or "1R unavailable"
    elif not isinstance(daily, dict):
        unavailable["one_r_available"] = "daily budget not computed (your tracked trades were not read)"
    elif _num(daily.get("one_r_available")) is None:
        unavailable["one_r_available"] = ("daily budget UNAVAILABLE: "
                                          + "; ".join((daily.get("unavailable") or {}).values() or ["unknown"]))
    else:
        out["one_r_available"] = daily["one_r_available"]
    out["budget"] = out["one_r_available"]
    parts: dict[str, int | None] = {}
    if planned is not None and planned > 0:
        if out["one_r_available"] is not None:
            parts["risk"] = int(out["one_r_available"] // planned)
        else:
            parts["risk"] = None
            if one_r is not None:   # shown only as "at most", never "fits"
                out["at_most"] = {"by": "risk (1R before the daily budget)", "lots": int(one_r // planned)}
    else:
        parts["risk"] = None
    if parts["risk"] is None:
        unavailable["risk"] = (unavailable.get("one_r_available") or unavailable.get("one_r")
                               or unavailable.get("costs") or unavailable.get("slippage")
                               or "all-in loss per lot unknown")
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
            out["worst_case_r"] = round(out["worst_case_per_lot"] / one_r, 2) if one_r else None
            if live is None:
                unavailable["cash"] = (budget.get("unavailable") or {}).get("live_cash") or "Kite live cash unknown"
                parts["cash"] = None
            else:
                parts["cash"] = int(live // out["cash_per_lot"])
    else:
        unavailable["margin"] = ("futures and short options need SPAN + exposure margin; Kite's order-margin "
                                 "calculation is outside the read-only allowlist (design open question 5)")
        parts["margin"] = None
    cap_rs = _num(budget.get("max_capital_per_trade_rupees"))
    if cap_rs is None:
        unavailable["capital"] = (budget.get("unavailable") or {}).get("max_capital_per_trade_rupees") or "capital cap unknown"
        parts["capital"] = None
    else:
        parts["capital"] = int(cap_rs // notional) if notional > 0 else None
    out["lots_that_fit_by_risk"] = parts.get("risk")
    out["lots_that_fit_by_cash"] = parts.get("cash")
    out["lots_that_fit_by_capital"] = parts.get("capital")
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
                rr_basis: str = "t1", spread: float | None = None) -> dict:
    """Additive, information-only `sizing` block for a pending entry card. Never raises: unknown inputs give
    UNAVAILABLE plus a reason. Option cards size in lots of the contract; equity cards in shares (lot size 1)."""
    kind = "OPTION" if str(subject.get("kind") or "").upper() == "OPTION" else "EQUITY"
    contract = subject.get("contract") if isinstance(subject.get("contract"), dict) else {}
    lot = _num(contract.get("lot_size")) if kind == "OPTION" else 1.0
    targets = [t for t in (subject.get("targets") or []) if _num(t) is not None]
    t_rate, n = _backtest_rate(backtest)
    try:
        out = idea_sizing(budget, cfg, entry=_num(subject.get("entry")), stop=_num(subject.get("stop")),
                          lot_size=int(lot) if lot else None, kind=kind,
                          side=str(subject.get("side") or "BUY").upper(), t1_rate=t_rate, n=n,
                          targets=targets, daily=daily, rr_basis=rr_basis, spread=spread,
                          exchange=contract.get("exchange") if kind == "OPTION" else None,
                          symbol=(contract.get("tradingsymbol") or contract.get("underlying")) if kind == "OPTION"
                          else None,
                          hold_sessions=hold if isinstance(hold := subject.get("hold_sessions"), int)
                          and not isinstance(hold, bool) else None)
    except Exception as exc:   # noqa: BLE001 - a display block must never break the inbox
        return {"label": LABEL, "enforced": False, "fit": "UNAVAILABLE", "lots_that_fit": None,
                "notes": [f"sizing not computed ({type(exc).__name__})"], "information_only": True, "decides": DECIDES}
    if out.get("fit") == "UNAVAILABLE":
        out["reason"] = out.get("text") or (out["notes"][0] if out.get("notes") else "sizing not computed")
    out["unit"] = "lots" if kind == "OPTION" else "shares"
    out["information_only"] = True
    out["decides"] = DECIDES
    return out
