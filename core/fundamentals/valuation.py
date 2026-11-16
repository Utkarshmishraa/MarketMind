"""Deterministic valuation (audit section 7): multiples, EV, WACC, DCF from FCFF, historical bands, bear / base / bull
scenarios and the re-rating split.

Each result keeps the REPORTED FACTS it used apart from the ASSUMPTIONS (the owner's or the model's: growth, margin,
WACC inputs, terminal growth, forward EPS) and carries a confidence that drops when an input is missing, derived or
assumed. Model outputs are labelled MODELLED; they are never a buy or sell word and never feed an alert.
EPS is always the DILUTED figure: a reported diluted EPS, or attributable profit over diluted shares. A basic EPS is
never used in its place.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from fundamentals.metrics import CONFIDENCE


class ValuationError(ValueError):
    """Inputs that make the model meaningless (terminal growth at or above WACC, a non-positive WACC)."""


@dataclass(frozen=True)
class Valued:
    name: str
    value: float | None
    unit: str
    facts: dict
    assumptions: dict
    confidence: str
    missing: tuple[str, ...] = field(default_factory=tuple)
    notes: tuple[str, ...] = field(default_factory=tuple)
    label: str = "COMPUTED"           # COMPUTED (facts only) | MODELLED (uses assumptions)
    parts: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def _conf(missing, assumed: int = 0, derived: int = 0) -> str:
    return "NONE" if missing else CONFIDENCE[min(assumed + derived, 2)]


def _missing(**inputs) -> tuple[str, ...]:
    return tuple(k for k, v in inputs.items() if v is None)


# ---- per-share basics ----
def diluted_eps(*, eps_diluted: float | None = None, pat_attributable_cr: float | None = None,
                shares_diluted: float | None = None) -> Valued:
    """Reported diluted EPS first; else attributable profit (rupees crore) over diluted shares (DERIVED)."""
    if eps_diluted is not None:
        return Valued("eps_diluted", eps_diluted, "INR_PER_SHARE", {"eps_diluted": eps_diluted}, {}, "HIGH")
    missing = _missing(pat_attributable_cr=pat_attributable_cr, shares_diluted=shares_diluted)
    if missing or not shares_diluted:
        return Valued("eps_diluted", None, "INR_PER_SHARE", {}, {}, "NONE", missing or ("shares_diluted is zero",))
    return Valued("eps_diluted", pat_attributable_cr * 1e7 / shares_diluted, "INR_PER_SHARE",
                  {"pat_attributable_cr": pat_attributable_cr, "shares_diluted": shares_diluted}, {}, "MEDIUM",
                  notes=("derived: attributable profit / diluted shares",))


def treasury_diluted_shares(basic_shares: float, price: float, options: list[tuple[float, float]]) -> float:
    """Diluted shares by the treasury-stock method: each in-the-money option (count, strike) adds count x (1 - strike /
    price); out-of-the-money options add nothing."""
    return basic_shares + sum(n * (1.0 - k / price) for n, k in options if price > k > 0 or k == 0)


# ---- multiples ----
def trailing_pe(price: float | None, eps_ttm_diluted: Valued) -> Valued:
    eps = eps_ttm_diluted.value
    missing = _missing(price=price, eps_ttm_diluted=eps) + eps_ttm_diluted.missing
    facts = {"price": price, "eps_ttm_diluted": eps, **eps_ttm_diluted.facts}
    if missing:
        return Valued("pe_trailing", None, "X", facts, {}, "NONE", missing)
    if eps <= 0:
        return Valued("pe_trailing", None, "X", facts, {}, "NONE", ("EPS not positive: PE undefined",))
    return Valued("pe_trailing", price / eps, "X", facts, {}, eps_ttm_diluted.confidence)


def forward_pe(price: float | None, eps_forward: float | None, source: str) -> Valued:
    """Price over a FORWARD diluted EPS, which is an assumption (``source`` says whose)."""
    missing = _missing(price=price, eps_forward=eps_forward)
    if missing or eps_forward <= 0:
        return Valued("pe_forward", None, "X", {"price": price}, {"eps_forward": eps_forward, "source": source}, "NONE",
                      missing or ("forward EPS not positive",), label="MODELLED")
    return Valued("pe_forward", price / eps_forward, "X", {"price": price},
                  {"eps_forward": eps_forward, "source": source}, _conf((), assumed=1), label="MODELLED")


def market_cap_cr(price: float | None, shares_outstanding: float | None) -> float | None:
    return None if None in (price, shares_outstanding) else price * shares_outstanding / 1e7


def enterprise_value(*, market_cap: float | None, total_debt: float | None, cash: float | None,
                     liquid_investments: float | None = None, minority_interest: float | None = None,
                     preference_capital: float | None = None) -> Valued:
    """EV = market cap + debt - cash - liquid investments + minority interest + preference capital (rupees crore).
    Unreported minority / preference / liquid investments count as 0 and lower the confidence."""
    facts = {"market_cap": market_cap, "total_debt": total_debt, "cash": cash, "liquid_investments": liquid_investments,
             "minority_interest": minority_interest, "preference_capital": preference_capital}
    missing = _missing(market_cap=market_cap, total_debt=total_debt, cash=cash)
    if missing:
        return Valued("enterprise_value", None, "INR_CR", facts, {}, "NONE", missing)
    zeroed = [k for k in ("liquid_investments", "minority_interest", "preference_capital") if facts[k] is None]
    ev = market_cap + total_debt - cash - (liquid_investments or 0.0) + (minority_interest or 0.0) + \
        (preference_capital or 0.0)
    return Valued("enterprise_value", ev, "INR_CR", facts, {}, _conf((), derived=1 if zeroed else 0),
                  notes=tuple(f"{k} not reported: taken as 0" for k in zeroed))


def ev_ebitda(ev: Valued, ebitda_ttm: float | None) -> Valued:
    missing = ev.missing + _missing(ebitda_ttm=ebitda_ttm)
    facts = {**ev.facts, "ebitda_ttm": ebitda_ttm}
    if missing or ev.value is None:
        return Valued("ev_ebitda", None, "X", facts, {}, "NONE", missing or ("EV missing",))
    if ebitda_ttm <= 0:
        return Valued("ev_ebitda", None, "X", facts, {}, "NONE", ("EBITDA not positive",))
    return Valued("ev_ebitda", ev.value / ebitda_ttm, "X", facts, {}, ev.confidence, notes=ev.notes)


def price_to_book(price: float | None, net_worth_cr: float | None, shares_outstanding: float | None) -> Valued:
    facts = {"price": price, "net_worth_cr": net_worth_cr, "shares_outstanding": shares_outstanding}
    missing = _missing(**facts)
    if missing or not shares_outstanding or net_worth_cr <= 0:
        return Valued("pb", None, "X", facts, {}, "NONE", missing or ("book value not positive",))
    return Valued("pb", price / (net_worth_cr * 1e7 / shares_outstanding), "X", facts, {}, "HIGH")


# ---- cost of capital and DCF ----
def wacc(*, rf: float, beta: float, erp: float, kd_pre_tax: float, tax_rate: float, equity_value: float,
         debt_value: float, sources: dict | None = None) -> Valued:
    """WACC = E/(D+E) ke + D/(D+E) kd (1 - t), ke = rf + beta x ERP. Rates as decimals. Every input is an assumption
    with its source (rf from the RBI page, ERP an owner setting, beta a regression)."""
    if equity_value <= 0 or debt_value < 0:
        raise ValuationError("equity value must be positive and debt not negative")
    ke = rf + beta * erp
    kd = kd_pre_tax * (1.0 - tax_rate)
    total = equity_value + debt_value
    value = equity_value / total * ke + debt_value / total * kd
    assumptions = {"rf": rf, "beta": beta, "erp": erp, "kd_pre_tax": kd_pre_tax, "tax_rate": tax_rate,
                   "sources": sources or {}}
    return Valued("wacc", value, "RATE", {"equity_value": equity_value, "debt_value": debt_value}, assumptions,
                  _conf((), assumed=1), label="MODELLED", parts={"ke": ke, "kd_after_tax": kd})


def fcff(*, ebit: float, tax_rate: float, depreciation: float, capex: float, change_in_nwc: float) -> float:
    """FCFF = EBIT (1 - t) + D&A - capex - change in net working capital."""
    return ebit * (1.0 - tax_rate) + depreciation - capex - change_in_nwc


def dcf(*, fcff_forecast: list[float], wacc_rate: float, terminal_growth: float, net_debt_cr: float | None,
        minority_interest_cr: float | None, diluted_shares: float | None, non_operating_assets_cr: float = 0.0,
        assumptions: dict | None = None) -> Valued:
    """Enterprise value = sum FCFF_t / (1+W)^t + TV / (1+W)^N with TV = FCFF_N (1+g) / (W - g); equity = EV - net debt
    - minorities + non-operating assets; value per share = equity / DILUTED shares (rupees; FCFF in rupees crore).
    g >= W is refused (the perpetuity has no finite value)."""
    if not fcff_forecast:
        raise ValuationError("no cash-flow forecast")
    if wacc_rate <= 0:
        raise ValuationError("WACC must be positive")
    if terminal_growth >= wacc_rate:
        raise ValuationError(f"terminal growth {terminal_growth:.4f} must be below WACC {wacc_rate:.4f}")
    pv = [cf / (1.0 + wacc_rate) ** t for t, cf in enumerate(fcff_forecast, start=1)]
    n = len(fcff_forecast)
    tv = fcff_forecast[-1] * (1.0 + terminal_growth) / (wacc_rate - terminal_growth)
    pv_tv = tv / (1.0 + wacc_rate) ** n
    ev = sum(pv) + pv_tv
    facts = {"net_debt_cr": net_debt_cr, "minority_interest_cr": minority_interest_cr, "diluted_shares": diluted_shares,
             "non_operating_assets_cr": non_operating_assets_cr}
    assumed = {"fcff_forecast": list(fcff_forecast), "wacc": wacc_rate, "terminal_growth": terminal_growth,
               **(assumptions or {})}
    parts = {"pv_explicit_cr": sum(pv), "terminal_value_cr": tv, "pv_terminal_cr": pv_tv, "enterprise_value_cr": ev,
             "terminal_share_pct": pv_tv / ev * 100.0 if ev else None}
    missing = _missing(net_debt_cr=net_debt_cr, diluted_shares=diluted_shares)
    if missing:
        return Valued("dcf_value_per_share", None, "INR_PER_SHARE", facts, assumed, "NONE", missing, label="MODELLED",
                      parts=parts)
    notes = () if minority_interest_cr is not None else ("minority interest not reported: taken as 0",)
    equity = ev - net_debt_cr - (minority_interest_cr or 0.0) + non_operating_assets_cr
    parts["equity_value_cr"] = equity
    return Valued("dcf_value_per_share", equity * 1e7 / diluted_shares, "INR_PER_SHARE", facts, assumed,
                  _conf((), assumed=1, derived=1 if notes else 0), notes=notes, label="MODELLED", parts=parts)


def project_fcff(*, base_revenue_cr: float, growth: float, ebit_margin: float, tax_rate: float, reinvestment_rate: float,
                 years: int) -> list[float]:
    """A plain projection: revenue grows at ``growth``; FCFF = EBIT (1 - t) x (1 - reinvestment rate)."""
    out, revenue = [], base_revenue_cr
    for _ in range(years):
        revenue *= 1.0 + growth
        out.append(revenue * ebit_margin * (1.0 - tax_rate) * (1.0 - reinvestment_rate))
    return out


SCENARIOS = ("bear", "base", "bull")


def scenarios(*, base_revenue_cr: float, net_debt_cr: float | None, minority_interest_cr: float | None,
              diluted_shares: float | None, cases: dict[str, dict], price: float | None = None) -> dict:
    """Bear / base / bull values per share from the same facts and three stated sets of assumptions (growth,
    ebit_margin, tax_rate, reinvestment_rate, years, wacc, terminal_growth). Each case is MODELLED; ``vs_price_pct``
    compares with today's price only as arithmetic."""
    out = {}
    for name in SCENARIOS:
        if name not in cases:
            raise ValuationError(f"scenario {name} missing (bear, base and bull are all required)")
        c = cases[name]
        flows = project_fcff(base_revenue_cr=base_revenue_cr, growth=c["growth"], ebit_margin=c["ebit_margin"],
                             tax_rate=c["tax_rate"], reinvestment_rate=c["reinvestment_rate"], years=c["years"])
        v = dcf(fcff_forecast=flows, wacc_rate=c["wacc"], terminal_growth=c["terminal_growth"], net_debt_cr=net_debt_cr,
                minority_interest_cr=minority_interest_cr, diluted_shares=diluted_shares, assumptions=dict(c))
        out[name] = {**v.as_dict(), "vs_price_pct": (v.value / price - 1.0) * 100.0 if v.value and price else None}
    vals = [out[n]["value"] for n in SCENARIOS]
    out["ordered"] = all(v is not None for v in vals) and vals[0] <= vals[1] <= vals[2]
    return out


# ---- history and re-rating ----
def band(history: list[float | None], current: float | None) -> Valued:
    """Today's multiple against its own history: percentile (share of past values at or below it), mean, standard
    deviation, z-score and the number of observations. Missing past values are dropped and counted."""
    values = [v for v in history if v is not None and math.isfinite(v)]
    dropped = len(history) - len(values)
    facts = {"n": len(values), "dropped": dropped, "current": current}
    if current is None or len(values) < 2:
        return Valued("band", None, "PCT", facts, {}, "NONE", ("current" if current is None else "history < 2",))
    mean = sum(values) / len(values)
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
    pct = sum(v <= current for v in values) / len(values) * 100.0
    conf = "HIGH" if len(values) >= 250 else "MEDIUM" if len(values) >= 60 else "LOW"
    return Valued("band", pct, "PCT", facts, {}, conf, parts={"mean": mean, "sd": sd,
                                                             "z": (current - mean) / sd if sd else None})


def rerating_split(*, price_0: float, price_1: float, eps_0: float | None, eps_1: float | None,
                   dividends: float = 0.0) -> Valued:
    """ln((P1 + D) / P0) = ln(EPS1 / EPS0) + ln(PE1 / PE0) + dividend part. The verdict names what moved the price:
    EARNINGS (upgrade or downgrade), MULTIPLE (re-rating or de-rating) or BOTH (each at least a third of the move, same
    direction). Diluted EPS, both positive; otherwise PE is undefined and nothing is split."""
    facts = {"price_0": price_0, "price_1": price_1, "eps_0": eps_0, "eps_1": eps_1, "dividends": dividends}
    if eps_0 is None or eps_1 is None:
        return Valued("rerating_split", None, "LOG", facts, {}, "NONE", _missing(eps_0=eps_0, eps_1=eps_1))
    if eps_0 <= 0 or eps_1 <= 0 or price_0 <= 0 or price_1 <= 0:
        return Valued("rerating_split", None, "LOG", facts, {}, "NONE", ("EPS or price not positive: PE undefined",))
    earnings = math.log(eps_1 / eps_0)
    multiple = math.log((price_1 / eps_1) / (price_0 / eps_0))
    income = math.log((price_1 + dividends) / price_1)
    total = earnings + multiple + income
    price_part = earnings + multiple
    if abs(price_part) < 1e-12:
        verdict = "UNCHANGED"
    elif earnings * price_part > 0 and multiple * price_part > 0 and \
            min(abs(earnings), abs(multiple)) >= abs(price_part) / 3.0:
        verdict = "BOTH"
    elif abs(earnings) >= abs(multiple):
        verdict = "EARNINGS_UPGRADE" if earnings > 0 else "EARNINGS_DOWNGRADE"
    else:
        verdict = "MULTIPLE_RERATING" if multiple > 0 else "MULTIPLE_DERATING"
    return Valued("rerating_split", total, "LOG", facts, {}, "HIGH",
                  parts={"earnings_log": earnings, "multiple_log": multiple, "dividend_log": income, "verdict": verdict,
                         "earnings_pct_of_move": earnings / price_part * 100.0 if price_part else None})
