"""Checks of the one option pricer against recorded quotes, the out-of-sample comparison of three pricing models, and
the "model versus market" read of one alert contract (owner 16 Nov 2026, pricing model). MODEL research output only:
never a gate, a size or an approval (D-006).

* ``round_trip``        mid -> Black-76 IV (the one solver) -> price -> IV again: the error in rupees and vol points.
* ``solver_state``      why an IV is missing: SOLVED / BELOW_INTRINSIC / ABOVE_UPPER_BOUND / OUTSIDE_BAND / EXPIRED /
                        BAD_INPUT (shared.contracts.strategy_math.solve_iv on the forward: Black-Scholes with the
                        dividend yield equal to the rate is Black-76); bucketed by moneyness and time to expiry.
* ``parity_residuals``  (C - P) - e^(-rT) (F - K) per strike for each forward a caller names (the same-expiry future,
                        the spot carried at the rate, the parity forward).
* ``greeks_check``      option_facts' delta, gamma, vega and calendar-day theta against central finite differences of
                        option_facts.bs_price.
* ``oos_errors``        prices of a LATER snapshot from parameters of an EARLIER one: Black-76 with the earlier ATM IV,
                        Black-76 with the earlier smile at the new log-moneyness (sticky moneyness), and the earlier
                        Merton-Q law; with the later ATM IV known, the earlier smile shape and the earlier jump law moved
                        to that level ("anchored"); errors in rupees and half-spreads, by moneyness bucket.
* ``model_vs_market``   one contract: its market IV against the smile-fitted value and against the realised-volatility
                        forecast over the hold (backtest.quant.volatility), and the premium change expected for the
                        expected move with the time decay, priced on the smile rather than a flat IV.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Sequence

import numpy as np

from backtest.quant import pricing
from backtest.quant import surface as sf
from shared.contracts import option_facts as of

LABEL = "MODEL"
TTE_BUCKETS = ((1.0, "expiry day"), (3.0, "1-2 days"), (8.0, "3-7 days"), (31.0, "8-30 days"), (math.inf, "over 30 days"))
MONEYNESS_EDGES = ((-math.inf, -2.0, "deep OTM"), (-2.0, -0.5, "OTM"), (-0.5, 0.5, "ATM"), (0.5, 2.0, "ITM"),
                   (2.0, math.inf, "deep ITM"))   # in ATM standard deviations, positive = in the money


def tte_bucket(years: float) -> str:
    days = years * 365.0
    return next(name for edge, name in TTE_BUCKETS if days < edge)


def moneyness_z(strike: float, forward: float, years: float, atm_iv: float, side: str) -> float:
    """How far in the money, in ATM standard deviations: ln(F / K) / (atm sqrt(T)) for a call, the opposite for a put."""
    x = math.log(forward / strike) / (atm_iv * math.sqrt(max(years, 1e-9)))
    return x if side == "CE" else -x


def moneyness_bucket(z: float) -> str:
    return next(name for lo, hi, name in MONEYNESS_EDGES if lo <= z < hi)


def round_trip(quotes: Sequence[dict], forward: float, years: float, rate: float) -> list[dict]:
    """Per quote with a ``mid``: IV, repriced value, error in rupees and in vol points (None where no IV)."""
    out = []
    for q in quotes:
        iv = of.black76_implied_vol(q["mid"], forward, q["strike"], years, rate, q["side"])
        if iv is None:
            out.append({**q, "iv": None})
            continue
        rep = of.black76_price(forward, q["strike"], years, iv, rate, q["side"])
        iv2 = of.black76_implied_vol(rep, forward, q["strike"], years, rate, q["side"])
        out.append({"strike": q["strike"], "side": q["side"], "mid": q["mid"], "iv": iv, "repriced": rep,
                    "err_rupees": rep - q["mid"], "err_vol_points": None if iv2 is None else 100 * (iv2 - iv)})
    return out


def solver_state(price: float, forward: float, strike: float, years: float, rate: float, side: str) -> str:
    from shared.contracts.strategy_math import solve_iv
    return solve_iv(price, forward, strike, years, rate, rate, side)["state"]


def solver_table(quotes: Sequence[dict], forward: float, years: float, rate: float, atm_iv: float) -> dict:
    """{(moneyness bucket, tte bucket): {state: count}} for every two-sided quote's mid."""
    table: dict = defaultdict(lambda: defaultdict(int))
    for q in quotes:
        st = solver_state(q["mid"], forward, q["strike"], years, rate, q["side"])
        z = moneyness_z(q["strike"], forward, years, atm_iv, q["side"])
        table[(moneyness_bucket(z), tte_bucket(years))][st] += 1
    return {k: dict(v) for k, v in table.items()}


def parity_residuals(quotes: Sequence[dict], forwards: dict, years: float, rate: float) -> dict:
    """{forward name: [residual rupees per strike with both mids]}; residual = (C - P) - e^(-rT) (F - K)."""
    by_k: dict = defaultdict(dict)
    for q in quotes:
        by_k[q["strike"]][q["side"]] = q["mid"]
    disc = math.exp(-rate * years)
    return {name: [(v["CE"] - v["PE"]) - disc * (f - k) for k, v in sorted(by_k.items()) if "CE" in v and "PE" in v]
            for name, f in forwards.items() if f}


def greeks_check(spots: Sequence[float] = (0.8, 0.9, 0.97, 1.0, 1.03, 1.1, 1.2),
                 days: Sequence[float] = (0.5, 2, 7, 30, 90), vols: Sequence[float] = (0.10, 0.20, 0.40),
                 rate: float = 0.055) -> dict:
    """Largest absolute and relative gaps between option_facts' Greeks and central differences, strike 100."""
    worst = {g: {"abs": 0.0, "rel": 0.0} for g in ("delta", "gamma", "vega", "theta_per_day")}
    k = 100.0
    for m in spots:
        s = k * m
        for d in days:
            t = d / 365.0
            for v in vols:
                for side in ("CE", "PE"):
                    p = lambda s_=s, t_=t, v_=v: of.bs_price(s_, k, t_, v_, rate, side)
                    hs, hv, ht = s * 1e-4, 1e-4, min(t * 1e-3, 1e-5)
                    fd = {"delta": (p(s + hs) - p(s - hs)) / (2 * hs),
                          "gamma": (p(s + hs) - 2 * p() + p(s - hs)) / hs ** 2,
                          "vega": (p(v_=v + hv) - p(v_=v - hv)) / (2 * hv),
                          "theta_per_day": -(p(t_=t + ht) - p(t_=t - ht)) / (2 * ht) / of.DAYS_PER_YEAR}
                    an = {"delta": of.bs_delta(s, k, t, v, rate, side), "gamma": of.bs_gamma(s, k, t, v, rate),
                          "vega": of.bs_vega(s, k, t, v, rate),
                          "theta_per_day": of.bs_theta_per_day(s, k, t, v, rate, side)}
                    for g in worst:
                        gap = abs(an[g] - fd[g])
                        worst[g]["abs"] = max(worst[g]["abs"], gap)
                        if abs(fd[g]) > 1e-6:
                            worst[g]["rel"] = max(worst[g]["rel"], gap / abs(fd[g]))
    return worst


# ── out-of-sample comparison ────────────────────────────────────────────────────────────────────────────────────
def oos_errors(train: dict, train_law: dict | None, test_quotes: Sequence[dict], *, forward: float, years: float,
               rate: float, test_atm: float | None = None) -> list[dict]:
    """Price each clean OTM test quote with the models fitted earlier. ``train``: an expiry_surface result (OK);
    ``train_law``: a calibrate_q result (or None); ``test_atm``: the later snapshot's own ATM IV, which adds the
    "anchored" model (the earlier smile's shape moved to the later ATM level: what a card does when it knows the live
    ATM IV but not the live smile). Rows carry the moneyness bucket and the half-spread."""
    atm, fit = train.get("atm_iv"), train.get("fit", {})
    shift = (test_atm - sf.smile_iv(fit, 0.0)) if test_atm and sf.smile_iv(fit, 0.0) else None
    law = pricing.MertonQ(**train_law["law"]) if train_law and train_law.get("state") == "OK" else None
    law_now = pricing.anchored(law, forward, years, rate, test_atm) if law is not None and test_atm else None
    rows = []
    for q in test_quotes:
        k = math.log(q["strike"] / forward)
        if (q["side"] == "CE") != (k >= 0) or not atm:
            continue
        half = max(0.5 * (q["ask"] - q["bid"]), 0.5 * sf.TICK)
        siv = sf.smile_iv(fit, k)
        row = {"strike": q["strike"], "side": q["side"], "mid": q["mid"], "half": half,
               "bucket": moneyness_bucket(moneyness_z(q["strike"], forward, years, atm, q["side"])),
               "flat": of.black76_price(forward, q["strike"], years, atm, rate, q["side"]) - q["mid"],
               "surface": None if siv is None else of.black76_price(forward, q["strike"], years, siv, rate,
                                                                    q["side"]) - q["mid"],
               "merton": None if law is None else pricing.price(law, forward, q["strike"], years, rate,
                                                               q["side"]) - q["mid"],
               "anchored": None if siv is None or shift is None or siv + shift <= 0 else of.black76_price(
                   forward, q["strike"], years, siv + shift, rate, q["side"]) - q["mid"],
               "merton_anchored": None if law_now is None else pricing.price(law_now, forward, q["strike"], years,
                                                                             rate, q["side"]) - q["mid"]}
        rows.append(row)
    return rows


MODELS = ("flat", "surface", "merton", "anchored", "merton_anchored")


def summarise_oos(rows: Sequence[dict], models: Sequence[str] = MODELS) -> dict:
    """Per moneyness bucket and 'all': n, MAE in rupees, median |error| in half-spreads, share inside the spread, and
    how many quotes each model could price (the smile does not extrapolate)."""
    groups: dict = defaultdict(list)
    for r in rows:
        groups[r["bucket"]].append(r)
        groups["all"].append(r)
    out = {}
    for name, rs in groups.items():
        out[name] = {"n": len(rs)}
        for m in models:
            e = np.asarray([r[m] for r in rs if r[m] is not None])
            h = np.asarray([r["half"] for r in rs if r[m] is not None])
            out[name][m] = None if not len(e) else {
                "priced": int(len(e)), "mae_rupees": float(np.mean(np.abs(e))),
                "median_half_spreads": float(np.median(np.abs(e) / h)), "inside_spread": float(np.mean(np.abs(e) <= h)),
                "bias_rupees": float(np.mean(e))}
    return out


# ── one contract: model versus market ───────────────────────────────────────────────────────────────────────────
def model_vs_market(*, side: str, strike: float, bid: float, ask: float, forward: float, years: float, rate: float,
                    smile: dict, forecast: dict, hold_years: float, expected_move: float | None = None,
                    min_points: int = sf.MIN_POINTS) -> dict:
    """The labelled read of one alert contract (see module text). ``smile``: an expiry_surface result of the same root
    and expiry at (or just before) the alert; ``forecast``: volatility.hold_forecast over the hold; ``expected_move``:
    the log move of the forward over the hold (default one forecast standard deviation in the option's direction).
    NOT ENOUGH DATA on a thin chain (fewer than ``min_points`` smile points, or a strike outside the liquid range)."""
    from backtest.quant import volatility as vol
    base = {"label": LABEL, "basis": "Black-76 on the parity forward; smile from recorded quotes; never a gate"}
    if not (bid and ask and bid > 0 and ask >= bid and forward > 0 and years > 0 and hold_years > 0):
        return {**base, "state": "INVALID", "reason": "a two-sided quote, a forward and positive times are needed"}
    mid = 0.5 * (bid + ask)
    iv = of.black76_implied_vol(mid, forward, strike, years, rate, side)
    fit = smile.get("fit") or {}
    points = int(fit.get("points") or 0)
    k = math.log(strike / forward)
    siv = sf.smile_iv(fit, k)
    if iv is None:
        return {**base, "state": "INVALID", "reason": "no volatility explains the mid", "smile_points": points}
    if fit.get("state") != "OK" or points < min_points or siv is None:
        return {**base, "state": "NOT ENOUGH DATA", "smile_points": points, "market_iv": iv,
                "reason": "thin chain: too few clean quotes, or the strike is outside the liquid range"}
    atm = sf.smile_iv(fit, 0.0)
    rd = vol.implied_vs_forecast(iv=iv, hold_years=hold_years, forecast=forecast, spot=forward, strike=strike,
                                 years_to_expiry=years, rate=rate, side=side, bid=bid, ask=ask, atm_iv=atm,
                                 forward=forward)
    if expected_move is None and forecast.get("state") == "OK":
        expected_move = math.sqrt(max(float(forecast["variance"]), 0.0)) * (1 if side == "CE" else -1)
    t1 = max(years - hold_years, 1e-6)
    out = {**base, "state": "OK", "market_iv": iv, "surface_iv": siv,
           "vs_surface_vol_points": 100 * (iv - siv), "fit_rmse_vol_points": fit["rmse_vol_points"],
           "smile_points": points, "atm_iv": atm, "vs_forecast": rd, "forecast_days": forecast.get("days"),
           "mid": mid, "half_spread": 0.5 * (ask - bid)}
    theta = of.black76_price(forward, strike, t1, siv, rate, side) - of.black76_price(forward, strike, years, siv,
                                                                                       rate, side)
    out["theta_over_hold_rupees"] = theta
    if expected_move is not None:
        f1 = forward * math.exp(expected_move)
        k1 = math.log(strike / f1)
        iv1 = sf.smile_iv(fit, k1)
        clamped = iv1 is None
        if clamped:
            iv1 = sf.smile_iv(fit, min(max(k1, fit["k_min"]), fit["k_max"]))
        on_smile = of.black76_price(f1, strike, t1, iv1, rate, side)
        flat = of.black76_price(f1, strike, t1, iv, rate, side)
        out.update({"expected_move": expected_move, "premium_after_move_surface": on_smile,
                    "change_surface_rupees": on_smile - mid, "change_flat_iv_rupees": flat - mid,
                    "smile_edge_used": clamped})
    return out
