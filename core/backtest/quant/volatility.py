"""Realised-volatility forecasts and the implied-against-forecast read of one option (owner 16 Nov 2026, workstream B2).
MODEL research output only: never a gate, a size or an approval.

* ``ewma_variance``    RiskMetrics exponentially weighted variance, sigma2_t = l sigma2_(t-1) + (1 - l) r_(t-1)^2
                       (J.P. Morgan / Reuters, RiskMetrics Technical Document, 4th ed. 1996: l = 0.94 for daily data).
* ``daily_realized``   one realised variance per session: the sum of squared intraday log returns (bars of one day).
* ``har_forecast``     HAR-RV (Corsi 2009, "A Simple Approximate Long-Memory Model of Realized Volatility", J. Financial
                       Econometrics 7(2):174-196): the mean RV of the next h sessions regressed (OLS) on the last day's,
                       week's (5) and month's (22) mean RV; forecast with its residual standard error.
* ``hold_forecast``    the variance expected over a HOLD window: the day's forecast (HAR when enough history, else EWMA)
                       times the window's share of the day's variance from the instrument's time-of-day profile.
* ``implied_vs_forecast`` compares VARIANCE OVER THE HOLD in one unit: implied = IV^2 x hold years (the same year clock
                       the IV was solved on) against the forecast. Never volatility against rupee premium. The rupee
                       view uses the option's own Greeks from the one pricer (shared.contracts.option_facts: Black-Scholes
                       or Black-76 on a forward): the delta-hedged gamma/theta result over the hold,
                       0.5 gamma S^2 (forecast variance - implied variance), set against the bid/ask spread paid.
                       Expiry inside the hold, a strike far from the money, skew against the ATM IV and an event inside
                       the hold are reported as caveats (an event day's IV holds an event premium ordinary days lack).
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Sequence

import numpy as np

from backtest.quant.seasonality import parse_ts

LABEL = "MODEL"


def ewma_variance(returns: Sequence[float], lam: float = 0.94, seed_n: int = 20) -> dict:
    """The EWMA variance forecast for the next step, started from the sample variance of the first ``seed_n``."""
    x = np.asarray([float(v) for v in returns if v is not None and math.isfinite(float(v))], dtype=float)
    if len(x) < seed_n + 5:
        return {"state": "NOT ENOUGH DATA", "n": int(len(x)), "needed": seed_n + 5}
    v = float(np.mean(x[:seed_n] ** 2))
    for r in x[seed_n:]:
        v = lam * v + (1.0 - lam) * r * r
    return {"state": "OK", "method": "ewma", "lambda": lam, "variance": v, "n": int(len(x))}


def daily_realized(bars: Sequence[dict]) -> list[tuple[str, float, int]]:
    """[(day, realised variance, returns)] from intraday bars (``ts``, ``close``), per IST date, oldest first; the
    overnight move is left out (it belongs to the gap model)."""
    by_day: dict = defaultdict(list)
    for b in bars:
        at = parse_ts(b.get("ts"))
        try:
            c = float(b["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if at is not None and c > 0:
            by_day[at.date().isoformat()].append((at, c))
    out = []
    for day in sorted(by_day):
        rows = sorted(by_day[day])
        r = [math.log(b / a) for (_, a), (_, b) in zip(rows, rows[1:])]
        if r:
            out.append((day, float(sum(v * v for v in r)), len(r)))
    return out


def har_forecast(rv: Sequence[float], horizon: int = 1, min_obs: int = 60) -> dict:
    """HAR-RV forecast of the mean daily RV over the next ``horizon`` sessions. Needs 22 + ``min_obs`` + horizon days."""
    y = np.asarray([float(v) for v in rv], dtype=float)
    n = len(y)
    if n < 22 + min_obs + horizon:
        return {"state": "NOT ENOUGH DATA", "n": n, "needed": 22 + min_obs + horizon}
    cs = np.concatenate([[0.0], np.cumsum(y)])

    def feats(t):          # regressors known at the end of day t (inclusive)
        return [1.0, y[t], (cs[t + 1] - cs[t - 4]) / 5.0, (cs[t + 1] - cs[t - 21]) / 22.0]
    rows, target = [], []
    for t in range(21, n - horizon):
        rows.append(feats(t))
        target.append((cs[t + 1 + horizon] - cs[t + 1]) / horizon)
    X, Y = np.asarray(rows), np.asarray(target)
    beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
    resid = Y - X @ beta
    dof = max(len(Y) - 4, 1)
    se = float(math.sqrt(float(resid @ resid) / dof))
    f = float(np.asarray(feats(n - 1)) @ beta)
    floor = float(np.min(y[y > 0])) if np.any(y > 0) else 0.0
    return {"state": "OK", "method": "har_rv", "variance": max(f, floor), "residual_se": se, "n": n,
            "fit_rows": int(len(Y)), "beta": [float(b) for b in beta], "horizon": horizon}


def hold_forecast(rv: Sequence[float], *, hold_share: float, horizon_days: int = 1, min_obs: int = 60,
                  ewma_lambda: float = 0.94) -> dict:
    """Forecast variance over a hold that covers ``hold_share`` of a day's intraday variance (from the time-of-day
    profile; > 1 for multi-day holds = whole days, add those as ``horizon_days``)."""
    har = har_forecast(rv, horizon_days, min_obs)
    if har["state"] == "OK":
        day, se, how = har["variance"], har["residual_se"], "har_rv"
    else:
        ew = ewma_variance(rv, ewma_lambda)
        if ew["state"] != "OK":
            return {"label": LABEL, "state": "NOT ENOUGH DATA", "days": len(rv)}
        day, se, how = ew["variance"], float(np.std(np.asarray(rv, dtype=float), ddof=1)), "ewma"
        # EWMA here smooths the RV series itself (a variance of variances is not modelled): se is the RV sample sd
    scale = float(hold_share) * max(int(horizon_days), 1)
    return {"label": LABEL, "state": "OK", "method": how, "variance": day * scale, "variance_se": se * scale,
            "days": len(rv), "hold_share": hold_share}


def implied_vs_forecast(*, iv: float, hold_years: float, forecast: dict, spot: float, strike: float,
                        years_to_expiry: float, rate: float, side: str, bid: float | None = None,
                        ask: float | None = None, atm_iv: float | None = None, forward: float | None = None,
                        event_in_hold: bool = False, band_se: float = 2.0) -> dict:
    """The cheap / rich read of one option over its hold, in variance units and in rupees per unit (see module text).
    ``iv`` and ``atm_iv`` are fractions solved on the ``hold_years`` / ``years_to_expiry`` clock. ``side`` CE or PE."""
    from shared.contracts import option_facts as of
    base = {"label": LABEL, "basis": "implied variance over the hold against forecast realised variance over the hold"}
    if forecast.get("state") != "OK":
        return {**base, "state": "NOT ENOUGH DATA", "reason": "no realised-volatility forecast"}
    if not (iv and iv > 0 and hold_years > 0 and years_to_expiry > 0 and spot > 0 and strike > 0):
        return {**base, "state": "INVALID", "reason": "iv, hold, expiry, spot and strike must be positive"}
    implied = iv * iv * hold_years
    fv, fse = float(forecast["variance"]), float(forecast.get("variance_se") or 0.0)
    if implied > fv + band_se * fse:
        read = "implied above forecast (premium rich for its expected movement)"
    elif implied < fv - band_se * fse:
        read = "implied below forecast (premium cheap for its expected movement)"
    else:
        read = "implied in line with forecast"
    under, r, disc = (forward, 0.0, math.exp(-rate * years_to_expiry)) if forward else (spot, rate, 1.0)
    gamma = disc * of.bs_gamma(under, strike, years_to_expiry, iv, r)
    delta = disc * of.bs_delta(under, strike, years_to_expiry, iv, r, side)
    vega = disc * of.bs_vega(under, strike, years_to_expiry, iv, r)
    theta_day = of.bs_theta_per_day(under, strike, years_to_expiry, iv, r, side) * disc
    gamma_pnl = 0.5 * gamma * under * under * (fv - implied)
    spread = (ask - bid) if (bid is not None and ask is not None and ask >= bid) else None
    caveats = []
    if hold_years >= years_to_expiry:
        caveats.append("the hold reaches expiry: the variance comparison does not hold near expiry")
    moneyness = math.log(strike / under)
    if abs(moneyness) > 2 * iv * math.sqrt(years_to_expiry):
        caveats.append("strike far from the money: gamma is small and the read is weak")
    if atm_iv:
        caveats.append(f"skew: this strike's IV is {100 * (iv - atm_iv):+.1f} vol points against the ATM IV")
    if event_in_hold:
        caveats.append("an event falls inside the hold: the IV carries an event premium the ordinary-day forecast lacks")
    return {**base, "state": "OK", "read": read, "implied_variance": implied, "forecast_variance": fv,
            "forecast_variance_se": fse, "forecast_method": forecast.get("method"),
            "implied_vol_hold": math.sqrt(implied), "forecast_vol_hold": math.sqrt(max(fv, 0.0)),
            "greeks": {"delta": delta, "gamma": gamma, "vega": vega, "theta_per_day": theta_day},
            "gamma_theta_rupees_per_unit": gamma_pnl, "spread_rupees_per_unit": spread,
            "after_spread_rupees_per_unit": None if spread is None else gamma_pnl - spread,
            "moneyness_log": moneyness, "caveats": caveats}
