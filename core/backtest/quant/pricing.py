"""Option pricing research: the Merton jump-diffusion price of a European option, its risk-neutral (Q) calibration to
option prices, and the gap between the Q law and the physical (P) law fitted from returns (owner 16 Nov 2026: "the
PRICING MODEL ... must be performed"). MODEL research output only: never a gate, a size or an approval (D-006).

Price (Merton 1976, "Option pricing when underlying stock returns are discontinuous", J. Financial Economics 3:125-144,
https://doi.org/10.1016/0304-405X(76)90022-2, eq. 16): conditional on n jumps before expiry the log price is normal, so
the price is a Poisson mixture of Black prices. Written on the FORWARD F of the option's own expiry (Black-76; NSE
index and stock options are European and settle in cash, so the same-expiry forward is the right underlying):

    price = e^(-rT) sum_n  e^(-lam T) (lam T)^n / n!  Black(F_n, K, T, sigma_n)
    F_n = F e^(-lam kappa T) (1 + kappa)^n,   sigma_n^2 = sigma^2 + n s^2 / T,   kappa = e^(m + s^2/2) - 1

(the same sum as Merton's form with lam' = lam (1 + kappa); this one keeps the plain Poisson weights). The sum stops
where the Poisson tail is below ``TAIL`` (``terms``). With lam = 0 it is exactly Black-76. Every Black price is the one
pricer (shared.contracts.option_facts.black76_price); nothing here re-implements Black-Scholes.

P and Q are different TYPES, so they cannot be mixed: ``MertonQ`` (implied by option prices: sigma, lam, m, s; the
drift is fixed by the rate and the forward) is what ``price`` and ``calibrate_q`` take and return;
``backtest.quant.jump.MertonParams`` with measure "P" is the law fitted from returns (``jump.fit_mle``). ``price``
refuses anything but a MertonQ and ``p_q_gap`` refuses a P law in the Q slot or the reverse.

Calibration (``calibrate_q``): bounded least squares (scipy.optimize.least_squares, trust-region reflective) of model
prices on quote MIDS of one root and expiry at one instant, each residual divided by the quote's half-spread ("spread":
a residual of 1 = the model sits at the bid or the ask) or by its Black vega ("vega": residual ~ an IV error), from
several starts. Bounds are UNCALIBRATED house inputs; a fit that ends on a bound is flagged, and a fit whose jump part
is not identified (the Jacobian has a near-zero singular value) says so.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Sequence

import numpy as np

from backtest.quant.jump import MertonParams
from backtest.quant.rng import path_blocks
from shared.contracts import option_facts as of

LABEL = "MODEL"
BASIS_Q = "implied by option prices (risk-neutral, Q)"
BASIS_P = "from past returns (physical, P)"
TAIL = 1e-12                # MATH: stop the Poisson sum once the remaining weight is below this
MAX_TERMS = 400             # MATH: hard cap on the sum (lam T above ~300 is outside any bound used here)
MIN_QUOTES = 6              # UNCALIBRATED: fewer clean quotes than this per expiry = NOT ENOUGH DATA (4 parameters)
DEFAULT_BOUNDS = {"sigma": (0.01, 2.0), "lam": (0.0, 50.0), "m": (-0.30, 0.30), "s": (0.005, 0.40)}   # UNCALIBRATED


@dataclass(frozen=True)
class MertonQ:
    """A risk-neutral Merton law implied by option prices. Annual sigma, lam (jumps a year), m and s (mean and sd of the
    log jump). No drift field: under Q the forward has none, and the rate comes with each price."""
    sigma: float
    lam: float
    m: float
    s: float

    def __post_init__(self):
        if self.sigma <= 0 or self.lam < 0 or self.s < 0:
            raise ValueError("sigma must be > 0, lam and s >= 0")

    @property
    def kappa(self) -> float:
        return math.exp(self.m + 0.5 * self.s * self.s) - 1.0

    def total_variance_rate(self) -> float:
        """Annual variance of the log return: sigma^2 + lam (m^2 + s^2)."""
        return self.sigma ** 2 + self.lam * (self.m ** 2 + self.s ** 2)

    def law(self, r: float, q: float = 0.0) -> MertonParams:
        """The simulation law of jump.simulate (measure Q, drift r - q)."""
        return MertonParams.risk_neutral(r=r, sigma=self.sigma, lam=self.lam, m=self.m, s=self.s, q=q)


def _require_q(law) -> MertonQ:
    if not isinstance(law, MertonQ):
        raise TypeError("an option price needs a risk-neutral MertonQ law (implied by option prices), "
                        "never a law fitted from returns")
    return law


def terms(lam_t: float) -> int:
    """How many Poisson terms keep the dropped weight below TAIL."""
    if lam_t <= 0:
        return 1
    n, p, tail = 0, math.exp(-lam_t), 1.0
    while n < MAX_TERMS:
        tail -= p
        if tail < TAIL:
            return n + 1
        n += 1
        p *= lam_t / n
    return MAX_TERMS


def price(law: MertonQ, forward: float, strike: float, years: float, rate: float, side: str, *,
          n_terms: int | None = None) -> float:
    """Merton price of a European option on the forward (see module text). ``n_terms`` cuts the sum (convergence
    tests); default: until the Poisson tail is below TAIL."""
    law = _require_q(law)
    if years <= 0:
        return max(0.0, forward - strike) if side == "CE" else max(0.0, strike - forward)
    lam_t = law.lam * years
    k = n_terms if n_terms is not None else terms(lam_t)
    lk = math.log1p(law.kappa) if law.kappa > -1 else 0.0
    total, logw = 0.0, -lam_t
    for n in range(k):
        if n:
            logw += math.log(lam_t) - math.log(n)
        fn = forward * math.exp(-law.lam * law.kappa * years + n * lk)
        vol = math.sqrt(law.sigma ** 2 + n * law.s ** 2 / years)
        total += math.exp(logw) * of.black76_price(fn, strike, years, vol, rate, side)
        if lam_t == 0:
            break
    return total


def anchored(law: MertonQ, forward: float, years: float, rate: float, atm_iv: float) -> MertonQ | None:
    """The same jump law with the diffusion sigma moved so the at-the-forward call prices at ``atm_iv`` (bisection);
    None when no sigma in the bounds does it (the jumps alone are already dearer than that IV)."""
    law = _require_q(law)
    target = of.black76_price(forward, forward, years, atm_iv, rate, "CE")
    lo, hi = DEFAULT_BOUNDS["sigma"]
    f = lambda s: price(MertonQ(s, law.lam, law.m, law.s), forward, forward, years, rate, "CE") - target
    if f(lo) > 0 or f(hi) < 0:
        return None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if f(mid) < 0:
            lo = mid
        else:
            hi = mid
    return MertonQ(0.5 * (lo + hi), law.lam, law.m, law.s)


def price_on_spot(law: MertonQ, spot: float, strike: float, years: float, rate: float, side: str,
                  div_yield: float = 0.0) -> float:
    """The same price with the forward from the spot: F = S e^((r - q) T)."""
    return price(law, spot * math.exp((rate - div_yield) * years), strike, years, rate, side)


def monte_carlo(law: MertonQ, spot: float, strike: float, years: float, rate: float, side: str, *, n_paths: int,
                seed: int, div_yield: float = 0.0) -> dict:
    """The discounted mean payoff over exact one-step Q paths (jump.simulate's law), with its standard error: the check
    that the series price is right."""
    p = _require_q(law).law(rate, div_yield)
    a = p.log_drift(years)
    vals = []
    for g, k in path_blocks(seed, n_paths):
        n = g.poisson(p.lam * years, size=k)
        x = a + n * p.m + np.sqrt(p.sigma ** 2 * years + n * p.s ** 2) * g.standard_normal(k)
        st = spot * np.exp(x)
        vals.append(np.maximum(st - strike, 0.0) if side == "CE" else np.maximum(strike - st, 0.0))
    pay = math.exp(-rate * years) * np.concatenate(vals)
    return {"price": float(pay.mean()), "se": float(pay.std(ddof=1) / math.sqrt(len(pay))), "paths": int(len(pay)),
            "seed": seed, "label": "SIMULATED"}


# ── calibration to option prices (Q) ───────────────────────────────────────────────────────────────────────────
def _clean(quotes: Sequence[dict]) -> list[dict]:
    out = []
    for q in quotes:
        try:
            bid, ask, k = float(q["bid"]), float(q["ask"]), float(q["strike"])
        except (KeyError, TypeError, ValueError):
            continue
        if bid > 0 and ask >= bid and k > 0 and q.get("side") in ("CE", "PE"):
            out.append({**q, "bid": bid, "ask": ask, "strike": k, "mid": 0.5 * (bid + ask)})
    return out


def _weights(rows: list[dict], forward: float, years: float, rate: float, weight: str, atm_iv: float) -> np.ndarray:
    if weight == "spread":
        return np.asarray([1.0 / max(0.5 * (r["ask"] - r["bid"]), of_tick()) for r in rows])
    if weight == "vega":
        disc = math.exp(-rate * years)
        return np.asarray([1.0 / max(disc * of.bs_vega(forward, r["strike"], years, atm_iv, 0.0) * 0.01, 1e-6)
                           for r in rows])
    raise ValueError("weight must be 'spread' or 'vega'")


def of_tick() -> float:
    """Half a tick: the smallest half-spread a quote can show (NSE option tick Rs 0.05)."""
    return 0.025


def calibrate_q(quotes: Sequence[dict], *, forward: float, years: float, rate: float, atm_iv: float,
                weight: str = "spread", bounds: dict | None = None) -> dict:
    """Fit a MertonQ to one expiry's quotes ({strike, side, bid, ask}) at one instant. Returns the law, the fit's
    errors (rupees, half-spreads, share of model prices inside the bid/ask), bound hits, identification and the number
    of quotes; NOT ENOUGH DATA below MIN_QUOTES clean quotes."""
    from scipy.optimize import least_squares
    rows = _clean(quotes)
    if len(rows) < MIN_QUOTES or not (forward > 0 and years > 0 and atm_iv > 0):
        return {"label": LABEL, "basis": BASIS_Q, "state": "NOT ENOUGH DATA", "quotes": len(rows)}
    b = {**DEFAULT_BOUNDS, **(bounds or {})}
    names = ("sigma", "lam", "m", "s")
    lo = np.asarray([b[n][0] for n in names])
    hi = np.asarray([b[n][1] for n in names])
    w = _weights(rows, forward, years, rate, weight, atm_iv)
    mids = np.asarray([r["mid"] for r in rows])

    def model(t):
        law = MertonQ(*(float(v) for v in t))
        return np.asarray([price(law, forward, r["strike"], years, rate, r["side"]) for r in rows])

    def resid(t):
        return (model(t) - mids) * w
    starts = [(atm_iv, 0.0, 0.0, 0.05), (0.9 * atm_iv, 1.0, -0.05, 0.05), (0.8 * atm_iv, 5.0, -0.02, 0.03),
              (0.8 * atm_iv, 20.0, -0.01, 0.02)]
    best = None
    for st in starts:
        x0 = np.clip(np.asarray(st, dtype=float), lo + 1e-9, hi - 1e-9)
        res = least_squares(resid, x0, bounds=(lo, hi), method="trf", x_scale="jac", max_nfev=400)
        if best is None or res.cost < best.cost:
            best = res
    t = best.x
    law = MertonQ(*(float(v) for v in t))
    fit = model(t)
    err = fit - mids
    half = np.asarray([max(0.5 * (r["ask"] - r["bid"]), of_tick()) for r in rows])
    hits = [n for i, n in enumerate(names) if (abs(t[i] - lo[i]) <= 1e-6 * max(1.0, abs(lo[i])) and n != "lam")
            or abs(t[i] - hi[i]) <= 1e-6 * max(1.0, abs(hi[i]))]
    sv = np.linalg.svd(best.jac, compute_uv=False) if best.jac.size else np.asarray([0.0])
    cond = float(sv[0] / sv[-1]) if sv[-1] > 0 else float("inf")
    jump_weight = law.lam * (law.m ** 2 + law.s ** 2) / law.total_variance_rate()
    return {"label": LABEL, "basis": BASIS_Q, "state": "OK", "quotes": len(rows), "weight": weight,
            "law": asdict(law), "kappa": law.kappa, "jump_share_of_variance": jump_weight,
            "rmse_rupees": float(np.sqrt(np.mean(err ** 2))), "mae_rupees": float(np.mean(np.abs(err))),
            "rmse_half_spreads": float(np.sqrt(np.mean((err / half) ** 2))),
            "inside_spread": float(np.mean(np.abs(err) <= half)), "bounds": b, "bounds_hit": hits,
            "condition_number": cond, "identified": bool(cond < 1e6 and law.lam > 1e-3),
            "forward": forward, "years": years, "rate": rate}


def stability(fits: Sequence[dict]) -> dict:
    """Across days (or snapshots) of one root and tenor: mean, sd and coefficient of variation of each Q parameter,
    the share of fits on a bound and the share identified. Fewer than 3 OK fits: NOT ENOUGH DATA."""
    ok = [f for f in fits if f.get("state") == "OK"]
    if len(ok) < 3:
        return {"state": "NOT ENOUGH DATA", "fits": len(ok)}
    out = {"state": "OK", "fits": len(ok), "on_bound": sum(bool(f["bounds_hit"]) for f in ok) / len(ok),
           "identified": sum(f["identified"] for f in ok) / len(ok), "params": {}}
    for n in ("sigma", "lam", "m", "s"):
        v = np.asarray([f["law"][n] for f in ok])
        mean, sd = float(v.mean()), float(v.std(ddof=1))
        out["params"][n] = {"mean": mean, "sd": sd, "cv": sd / abs(mean) if mean else None,
                            "min": float(v.min()), "max": float(v.max())}
    tv = np.asarray([f["jump_share_of_variance"] for f in ok])
    out["jump_share_of_variance"] = {"mean": float(tv.mean()), "sd": float(tv.std(ddof=1))}
    return out


def p_q_gap(physical: MertonParams, implied: MertonQ) -> dict:
    """What option prices imply (Q) against what returns show (P): diffusion vol, jump rate, jump size, the total
    annual variance and the expected jump drag lam kappa. A gap is a risk premium or a sampling error, never a
    forecast. P must come from returns (measure P) and Q from prices (MertonQ)."""
    if not isinstance(physical, MertonParams) or physical.measure != "P":
        raise TypeError("the first law must be a P law fitted from past returns (jump.fit_mle)")
    implied = _require_q(implied)
    var_p = physical.sigma ** 2 + physical.lam * (physical.m ** 2 + physical.s ** 2)
    var_q = implied.total_variance_rate()
    return {"label": LABEL, "p_basis": BASIS_P, "q_basis": BASIS_Q,
            "sigma": {"P": physical.sigma, "Q": implied.sigma}, "lam": {"P": physical.lam, "Q": implied.lam},
            "m": {"P": physical.m, "Q": implied.m}, "s": {"P": physical.s, "Q": implied.s},
            "total_vol": {"P": math.sqrt(var_p), "Q": math.sqrt(var_q)},
            "variance_ratio_q_over_p": var_q / var_p if var_p > 0 else None,
            "jump_drag": {"P": physical.lam * physical.kappa, "Q": implied.lam * implied.kappa}}
