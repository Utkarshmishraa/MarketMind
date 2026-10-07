"""T-323 capital-based risk budget: computed, DISPLAYED sizing numbers. Decision support only.

Nothing here enforces anything (T-362 / D-006: the rupee limits are advisory personal guardrails, guardrails.yaml). Nothing
places, sizes or routes an order, and no stop is ever tightened to make a lot fit (R-083): a lot that does not fit at the
technical stop is reported DOES_NOT_FIT. Unknown inputs yield null with a note, never a guess.
Design: docs/designs/T-323-risk-budget.md.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "risk_budget.yaml"
COSTS_PATH = Path(__file__).resolve().parents[1] / "config" / "costs.yaml"
LABEL = "PROPOSED SIZING - computed from your equity, not an approved limit"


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


def equity_from_body(body: Any) -> float | None:
    """Equity from a funds-like JSON body: equity | net | availableCash + utilizedMargin. None when not derivable."""
    if not isinstance(body, dict):
        return None
    for key in ("equity", "net"):
        v = _num(body.get(key))
        if v is not None and v > 0:
            return v
    cash, used = _num(body.get("availableCash")), _num(body.get("utilizedMargin"))
    if cash is not None and used is not None and cash + used > 0:
        return cash + used
    return None


def resolve_equity(cfg: dict, fetched: Any = None) -> tuple[float | None, str, str]:
    """(equity, source, note). Manual config wins; else a fetched body; else unknown (never guessed)."""
    eq = cfg.get("equity") if isinstance(cfg.get("equity"), dict) else {}
    manual = _num(eq.get("manual_rupees"))
    if manual is not None and manual > 0:
        return manual, "MANUAL", "Equity typed into risk_budget.equity.manual_rupees; not read from the broker."
    got = equity_from_body(fetched)
    if got is not None:
        return got, "FUNDS_ENDPOINT", "Read-only funds figure from the configured endpoint."
    return None, "UNKNOWN", ("Account equity is unknown: no read-only funds route exists yet and none was configured "
                             "(risk_budget.equity.manual_rupees or .source_url). Rupee 1R cannot be computed.")


def build_budget(cfg: dict, risk: dict, equity: float | None, source: str = "UNKNOWN",
                 equity_note: str | None = None) -> dict:
    """The GET /api/orchestrator/risk-budget body. `risk` is risk.yaml (kept for the signature; no limit is read from
    it). The rupee ceilings come from the advisory guardrails (config/guardrails.yaml) while enabled."""
    notes: list[str] = []
    lo, hi = _num(cfg.get("risk_pct_min")) or 0.5, _num(cfg.get("risk_pct_max")) or 2.0
    pct = _num(cfg.get("risk_pct"))
    if pct is None:
        pct = 1.0
        notes.append("risk_pct missing: 1.0 percent shown.")
    if not lo <= pct <= hi:
        notes.append(f"risk_pct {pct} is outside the allowed {lo}-{hi}; clamped for display.")
        pct = min(max(pct, lo), hi)
    k = _num(cfg.get("daily_limit_r")) or 3.0
    # T-362 / D-006: the rupee "ceilings" are the user's OPTIONAL ADVISORY guardrails (config/guardrails.yaml), shown
    # only while enabled; nothing blocks on them. `risk` (risk.yaml) holds no personal limit any more.
    from orchestrator import guardrails
    guard = guardrails.load()
    on = guard.get("enabled") is True
    cap_trade = _num(guard.get("per_trade_loss_rupees")) if on else None
    cap_day = _num(guard.get("daily_loss_rupees")) if on else None
    # T375-F6: only a finite, positive equity sizes anything; NaN / inf / zero / negative / non-numbers are unknown
    eq = _num(equity)
    if eq is not None and eq <= 0:
        eq = None
    if equity is not None and eq is None and not equity_note:
        equity_note = f"Equity {equity!r} is not a usable positive number: treated as unknown."
    equity = _num(equity)
    one_r = round(eq * pct / 100.0, 2) if eq else None
    daily = round(one_r * k, 2) if one_r is not None else None
    eff_trade = min((v for v in (one_r, cap_trade) if v is not None), default=None)
    eff_day = min((v for v in (daily, cap_day) if v is not None), default=None)
    confirmed = cfg.get("confirmed_by_user") is True
    # User decision 6 Oct 2026: cap on CAPITAL DEPLOYED per trade (position notional), 4 percent (supersedes 15, 20-30).
    clo = _num(cfg.get("max_capital_per_trade_pct_min")) or 1.0
    chi = _num(cfg.get("max_capital_per_trade_pct_max")) or 30.0
    cpct = _num(cfg.get("max_capital_per_trade_pct"))
    if cpct is None:
        cpct = 4.0
        notes.append("max_capital_per_trade_pct missing: 4 percent shown.")
    if not clo <= cpct <= chi:
        notes.append(f"max_capital_per_trade_pct {cpct} is outside the allowed {clo}-{chi}; clamped for display.")
        cpct = min(max(cpct, clo), chi)
    cap_rs = round(eq * cpct / 100.0, 2) if eq else None
    ceiling_binds = cap_trade is not None and (one_r is None or cap_trade < one_r)
    if equity is None or equity_note:
        notes.append(equity_note or "Equity unknown.")
    if one_r is not None and cap_trade is not None:
        notes.append("Calculated 1R is above your advisory per-trade guardrail; the guardrail is the lower." if one_r > cap_trade
                     else "Calculated 1R is below your advisory per-trade guardrail; the calculated value is the lower.")
    if not confirmed:
        notes.append("Risk percent NOT confirmed by the user: shown for review only (risk_budget.confirmed_by_user).")
    notes.append("Personal rupee limits are ADVISORY (D-006): no gate decides on them; the alert gates check alert "
                 "quality only.")
    return {"label": LABEL, "equity": equity, "equity_source": source, "risk_pct": pct,
            "allowed_risk_pct": [lo, hi], "one_r": one_r, "daily_limit_r": k, "daily_limit_rupees": daily,
            "ceilings": {"per_trade": cap_trade, "daily": cap_day, "source": "config/guardrails.yaml",
                         "enforcement": "ADVISORY", "enabled": on},
            "max_capital_per_trade_pct": cpct, "max_capital_per_trade_rupees": cap_rs,
            "per_trade_binding": "ceiling" if ceiling_binds else "risk" if one_r is not None else None,
            "effective_per_trade": eff_trade, "effective_daily": eff_day, "confirmed": confirmed,
            "enforced": False, "notes": notes}


# -- per-idea sizing ------------------------------------------------------------------------------------------

def round_trip_costs(entry: float, exit_price: float, quantity: int, costs: dict) -> float | None:
    """Option-buying round-trip charges in rupees (brokerage, STT on sell, exchange, SEBI, stamp on buy, GST)."""
    try:
        buy, sell = entry * quantity, exit_price * quantity
        brokerage = costs["brokerage"]["per_executed_order_rupees"] * costs["brokerage"]["orders_per_round_trip"]
        exch = (buy + sell) * costs["exchange"]["nse_txn_pct_of_premium"] / 100
        ipft = (buy + sell) * costs["exchange"]["ipft_rupees_per_crore"] / 1e7
        sebi = (buy + sell) * costs["sebi"]["turnover_fee_rupees_per_crore"] / 1e7
        stt = sell * costs["stt"]["sell_side_pct_of_premium"] / 100
        stamp = buy * costs["stamp_duty"]["buy_side_pct"] / 100
        gst = (brokerage + exch + sebi + ipft) * costs["gst"]["pct"] / 100
        return round(brokerage + exch + ipft + sebi + stt + stamp + gst, 2)
    except (KeyError, TypeError):
        return None


def slippage(entry: float, exit_price: float, quantity: int, costs: dict) -> float | None:
    s = costs.get("slippage") if isinstance(costs.get("slippage"), dict) else {}
    pct, tick = _num(s.get("fallback_pct_of_premium_per_side")), _num(s.get("min_rupees_per_unit_per_side"))
    if pct is None or tick is None:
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


def idea_sizing(budget: dict, cfg: dict, *, entry: float | None, stop: float | None, lot_size: int | None,
                lots: float | None = None, target1: float | None = None, kind: str = "OPTION",
                t1_rate: float | None = None, n: int | None = None, hit_rate_lb: float | None = None,
                costs: dict | None = None) -> dict:
    """Sizing block for one idea: lots that fit the effective per-trade budget at the TECHNICAL stop, required
    reward:risk and Kelly. Never moves the stop; never changes the enforced gate."""
    notes: list[str] = []
    out: dict[str, Any] = {"label": LABEL, "enforced": False, "confirmed": budget.get("confirmed", False),
                           "budget": budget.get("effective_per_trade"), "loss_per_lot_at_stop": None,
                           "costs_per_lot": None, "slippage_per_lot": None, "loss_per_lot_all_in": None,
                           "lots_that_fit": None, "lots_that_fit_by_risk": None,
                           "lots_that_fit_by_capital": None, "binding": None, "one_lot_notional": None,
                           "capital_cap_rupees": budget.get("max_capital_per_trade_rupees"), "fit": None, "required_reward_risk": None,
                           "reward_risk_t1": None, "hit_rate_lb": None, "kelly_full": None, "kelly_fractional": None,
                           "notes": notes}
    # T375-F7: NaN / inf levels are truthy and unequal to everything, so they are refused explicitly (not computed)
    if (any(_num(v) is None for v in (entry, stop, lot_size))
            or not (entry and stop and lot_size and entry != stop and lot_size > 0)):
        notes.append("Entry, stop or lot size missing: sizing not computed.")
        return out
    gross = abs(entry - stop) * lot_size
    out["loss_per_lot_at_stop"] = round(gross, 2)
    allow = cfg.get("allowance") if isinstance(cfg.get("allowance"), dict) else {}
    extra = 0.0
    if kind == "OPTION":
        costs = costs if costs is not None else _load(COSTS_PATH)
        if allow.get("include_costs", True):
            c = round_trip_costs(entry, stop, int(lot_size), costs)
            out["costs_per_lot"] = c
            if c is None:
                notes.append("Costs unavailable (costs.yaml unreadable): not included.")
            extra += c or 0.0
        if allow.get("include_slippage", True):
            s = slippage(entry, stop, int(lot_size), costs)
            out["slippage_per_lot"] = s
            if s is None:
                notes.append("Slippage allowance unavailable: not included.")
            extra += s or 0.0
    else:
        notes.append("Costs and slippage allowance are modelled for option buying only; not included here.")
    all_in = round(gross + extra, 2)
    out["loss_per_lot_all_in"] = all_in
    budget_rs = out["budget"]
    if budget_rs is None:
        notes.append("No per-trade budget available.")
    else:
        by_risk = int(budget_rs // all_in) if all_in > 0 else None
        notional = entry * lot_size
        out["one_lot_notional"] = round(notional, 2)
        cap_rs = budget.get("max_capital_per_trade_rupees")
        by_cap = int(cap_rs // notional) if cap_rs is not None and notional > 0 else None
        out["lots_that_fit_by_risk"], out["lots_that_fit_by_capital"] = by_risk, by_cap
        fit = by_risk if by_cap is None else by_cap if by_risk is None else min(by_risk, by_cap)
        if fit is not None:
            out["binding"] = ("capital" if by_cap is not None and (by_risk is None or by_cap < by_risk)
                              else budget.get("per_trade_binding") or "risk")
        out["lots_that_fit"] = fit
        out["fit"] = None if fit is None else ("DOES_NOT_FIT" if fit < 1 else "FITS")
        if out["fit"] == "DOES_NOT_FIT":
            notes.append("One lot at the technical stop exceeds the budget: skip it (the stop is never tightened)."
                         if out["binding"] != "capital" else
                         f"One lot costs {out['one_lot_notional']} to hold, above the capital cap {cap_rs}: skip it.")
        if lots is not None and fit is not None and lots > fit >= 1:
            notes.append(f"Planned {lots:g} lots exceed the {fit} that fit.")
    if budget.get("one_r") is None:
        notes.append("Equity unknown: the budget shown is the emergency ceiling only.")
    p_lb = _num(hit_rate_lb)
    if p_lb is None and _num(t1_rate) is not None and n:
        p_lb = wilson_lower(float(t1_rate), int(n), _num((cfg.get("expectancy") or {}).get("wilson_z")) or 1.96)
    if p_lb is None:
        notes.append("No validated hit rate: required reward:risk and Kelly are not computed (no fixed number invented).")
    else:
        out["hit_rate_lb"] = round(p_lb, 4)
        out["required_reward_risk"] = required_reward_risk(p_lb)
        rr = abs(target1 - entry) / abs(entry - stop) if target1 else None
        out["reward_risk_t1"] = None if rr is None else round(rr, 2)
        frac = _num((cfg.get("expectancy") or {}).get("kelly_fraction")) or 0.25
        out["kelly_full"] = kelly(p_lb, rr)
        out["kelly_fractional"] = kelly(p_lb, rr, frac)
        if out["kelly_full"] == 0.0:
            notes.append("Kelly is 0: the edge is not positive at this hit-rate lower bound and reward:risk.")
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


def item_sizing(budget: dict, cfg: dict, subject: dict, backtest: Any = None) -> dict:
    """Additive, information-only `sizing` block for a pending entry card (T-323). Never raises: unknown inputs give
    nulls plus a reason. Option cards size in lots of the contract; equity cards in shares (lot size 1)."""
    kind = "OPTION" if str(subject.get("kind") or "").upper() == "OPTION" else "EQUITY"
    contract = subject.get("contract") if isinstance(subject.get("contract"), dict) else {}
    lot = _num(contract.get("lot_size")) if kind == "OPTION" else 1.0
    targets = [t for t in (subject.get("targets") or []) if _num(t) is not None]
    t_rate, n = _backtest_rate(backtest)
    try:
        out = idea_sizing(budget, cfg, entry=_num(subject.get("entry")), stop=_num(subject.get("stop")),
                          lot_size=int(lot) if lot else None, kind=kind, t1_rate=t_rate, n=n,
                          target1=_num(targets[0]) if targets else None)
    except Exception as exc:   # noqa: BLE001 - a display block must never break the inbox
        return {"label": LABEL, "enforced": False, "fit": None, "notes": [f"sizing not computed ({type(exc).__name__})"]}
    if budget.get("equity") is None:
        out["reason"] = "equity unknown: the sizing shown is against the emergency ceiling only"
    elif out.get("fit") is None:
        out["reason"] = out["notes"][0] if out.get("notes") else "sizing not computed"
    out["unit"] = "lots" if kind == "OPTION" else "shares"
    out["information_only"] = True
    out["decides"] = "nothing: personal limits are advisory (D-006); this block is information only"
    return out
