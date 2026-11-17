"""Merton jump-diffusion: exact simulation, estimation with intervals, and checks against GBM (audit 16 Nov 2026,
section 5). SIMULATED / MODEL research output only; never a gate, never a size, never a trading word.

Model (Merton 1976, "Option pricing when underlying stock returns are discontinuous", J. Financial Economics 3:125-144,
https://doi.org/10.1016/0304-405X(76)90022-2):

    dS / S(-) = (mu - lam kappa) dt + sigma dW + (e^Y - 1) dN,   Y ~ N(m, s^2),   kappa = e^(m + s^2/2) - 1

Exact step of length d (no discretisation error): N ~ Poisson(lam d), and given N = n
    ln S(t+d) - ln S(t) ~ Normal((drift - sigma^2/2 - lam kappa) d + n m,  sigma^2 d + n s^2)

P and Q are separate objects (section 5.3). ``MertonParams.measure`` is required: "P" (physical, drift ``mu`` = the
expected return, estimated from past returns) or "Q" (risk-neutral, drift = r - q, never estimated from returns). A
simulator asked for one measure refuses the other. Under Q the discounted price e^(-(r-q)t) S_t is a martingale.

Estimators of the P law from returns (two, compared side by side):
* ``fit_mle``        maximum likelihood of the Poisson-mixture density (sum cut where the Poisson tail < 1e-12), bounded
                     quasi-Newton (L-BFGS-B) from several starts. The plain likelihood is unbounded when a component
                     collapses (Honore 1998, https://doi.org/10.2139/ssrn.61998), so sigma and s have lower bounds and
                     lam an upper bound (inputs, UNCALIBRATED); a fit ending on a bound is flagged.
* ``fit_threshold``  threshold estimator: diffusion variance from bipower variation (Barndorff-Nielsen and Shephard 2004,
                     J. Financial Econometrics 2(1):1-37), returns beyond ``k`` diffusion standard deviations counted as
                     jumps (Mancini 2009, Scand. J. Statistics 36(2):270-296).
Intervals: parametric bootstrap (simulate from the fit, refit), 90 % percentile intervals.
"""
from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass
from typing import Sequence

import numpy as np

from backtest.quant import LABEL
from backtest.quant.rng import generator, path_blocks

MEASURES = ("P", "Q")
TRADING_DAYS = 252          # MATH: the day-count convention of an annual rate (dt = 1 / 252 for one session)


@dataclass(frozen=True)
class MertonParams:
    measure: str
    sigma: float            # diffusion volatility, annual
    lam: float              # jump intensity, jumps per year
    m: float                # mean log jump size
    s: float                # sd of the log jump size
    mu: float | None = None     # P only: expected return, annual
    r: float | None = None      # Q only: risk-free rate, annual, continuous
    q: float = 0.0              # Q only: dividend yield (a future: q = r)

    def __post_init__(self):
        if self.measure not in MEASURES:
            raise ValueError("measure must be 'P' or 'Q'")
        if self.measure == "P" and (self.mu is None or self.r is not None):
            raise ValueError("a P law carries mu (expected return) and no r")
        if self.measure == "Q" and (self.r is None or self.mu is not None):
            raise ValueError("a Q law carries r (and q), never an estimated mu")
        if self.sigma < 0 or self.lam < 0 or self.s < 0:
            raise ValueError("sigma, lam and s must be >= 0")

    @property
    def kappa(self) -> float:
        return math.exp(self.m + 0.5 * self.s ** 2) - 1.0

    @property
    def drift(self) -> float:
        return float(self.mu) if self.measure == "P" else float(self.r) - float(self.q)

    def log_drift(self, dt: float) -> float:
        """The diffusion part's mean log return over dt: (drift - sigma^2/2 - lam kappa) dt."""
        return (self.drift - 0.5 * self.sigma ** 2 - self.lam * self.kappa) * dt

    @staticmethod
    def physical(mu: float, sigma: float, lam: float, m: float, s: float) -> "MertonParams":
        return MertonParams("P", sigma, lam, m, s, mu=mu)

    @staticmethod
    def risk_neutral(r: float, sigma: float, lam: float, m: float, s: float, q: float = 0.0) -> "MertonParams":
        return MertonParams("Q", sigma, lam, m, s, r=r, q=q)


def gbm(measure: str, sigma: float, mu: float | None = None, r: float | None = None, q: float = 0.0) -> MertonParams:
    """GBM as the lam = 0 case."""
    return MertonParams(measure, sigma, 0.0, 0.0, 0.0, mu=mu, r=r, q=q)


# ── simulation ──────────────────────────────────────────────────────────────────────────────────────────────────
def simulate(params: MertonParams, *, measure: str, s0: float, dt: float, steps: int, n_paths: int, seed: int) -> dict:
    """{"prices": (n_paths, steps + 1), "jumps": (n_paths, steps) counts, ...}. ``measure`` must equal the law's:
    a P law is never simulated as Q or the reverse."""
    if measure != params.measure:
        raise ValueError(f"a {params.measure} law cannot be simulated under {measure}")
    if s0 <= 0 or dt <= 0 or steps < 1 or n_paths < 1:
        raise ValueError("s0, dt, steps and n_paths must be positive")
    a = params.log_drift(dt)
    logs, jumps = [], []
    for g, k in path_blocks(seed, n_paths):
        n = g.poisson(params.lam * dt, size=(k, steps))
        z = g.standard_normal((k, steps))
        x = a + n * params.m + np.sqrt(params.sigma ** 2 * dt + n * params.s ** 2) * z
        logs.append(np.concatenate([np.zeros((k, 1)), np.cumsum(x, axis=1)], axis=1))
        jumps.append(n)
    prices = s0 * np.exp(np.vstack(logs))
    return {"label": LABEL, "measure": measure, "prices": prices, "jumps": np.vstack(jumps), "dt": dt, "steps": steps,
            "params": asdict(params), "seed": seed}


def martingale_check(params: MertonParams, *, s0: float, dt: float, steps: int, n_paths: int, seed: int) -> dict:
    """Q only: the mean discounted terminal price e^(-(r-q)T) S_T against s0, with its Monte Carlo SE."""
    if params.measure != "Q":
        raise ValueError("the martingale check is a Q-measure check")
    sim = simulate(params, measure="Q", s0=s0, dt=dt, steps=steps, n_paths=n_paths, seed=seed)
    disc = math.exp(-params.drift * dt * steps) * sim["prices"][:, -1]
    mean, se = float(disc.mean()), float(disc.std(ddof=1) / math.sqrt(len(disc)))
    return {"mean_discounted": mean, "se": se, "s0": s0, "z": (mean - s0) / se if se > 0 else 0.0,
            "passes": abs(mean - s0) <= 4 * se}


# ── analytic moments and density ────────────────────────────────────────────────────────────────────────────
def moments(params: MertonParams, dt: float) -> dict:
    """Cumulants of the log return over dt (section 5.4) and the price mean factor E[S_dt / S_0] = e^(drift dt)."""
    ld = params.lam * dt
    m, s = params.m, params.s
    return {"mean": params.log_drift(dt) + ld * m, "var": params.sigma ** 2 * dt + ld * (m * m + s * s),
            "c3": ld * (m ** 3 + 3 * m * s * s), "c4": ld * (m ** 4 + 6 * m * m * s * s + 3 * s ** 4),
            "price_mean_factor": math.exp(params.drift * dt)}


def _terms(lam_dt: float) -> int:
    if lam_dt <= 0:
        return 1
    n, p, tail = 0, math.exp(-lam_dt), 1.0
    while True:
        tail -= p
        if tail < 1e-12 or n > 200:
            return n + 1
        n += 1
        p *= lam_dt / n


def _mix_logpdf(x: np.ndarray, c: float, sigma2dt: float, lam_dt: float, m: float, s: float) -> np.ndarray:
    k = _terms(lam_dt)
    n = np.arange(k)
    logw = -lam_dt + n * math.log(lam_dt) - np.array([math.lgamma(i + 1) for i in n]) if lam_dt > 0 else np.zeros(1)
    var = sigma2dt + n * s * s
    mean = c + n * m
    z = (x[:, None] - mean[None, :]) ** 2 / var[None, :]
    comp = logw[None, :] - 0.5 * (np.log(2 * math.pi * var)[None, :] + z)
    top = comp.max(axis=1, keepdims=True)
    return (top + np.log(np.exp(comp - top).sum(axis=1, keepdims=True))).ravel()


def log_density(x: Sequence[float], params: MertonParams, dt: float) -> np.ndarray:
    return _mix_logpdf(np.asarray(x, dtype=float), params.log_drift(dt), params.sigma ** 2 * dt, params.lam * dt,
                       params.m, params.s)


def mixture_tail(params: MertonParams, dt: float, lo: float, hi: float) -> float:
    """P(X < lo) + P(X > hi) for the log return X over dt."""
    from scipy.stats import norm
    ld = params.lam * dt
    k = _terms(ld)
    total = 0.0
    for n in range(k):
        w = math.exp(-ld + (n * math.log(ld) if ld > 0 else 0.0) - math.lgamma(n + 1)) if (ld > 0 or n == 0) else 0.0
        sd = math.sqrt(params.sigma ** 2 * dt + n * params.s ** 2)
        mu = params.log_drift(dt) + n * params.m
        total += w * (norm.cdf(lo, mu, sd) + norm.sf(hi, mu, sd))
    return float(total)


# ── estimation (P law from returns) ─────────────────────────────────────────────────────────────────────────
def _clean(returns: Sequence[float]) -> np.ndarray:
    return np.asarray([float(v) for v in returns if v is not None and math.isfinite(float(v))], dtype=float)


def _to_params(theta, dt: float) -> MertonParams:
    c, sigma, lam, m, s = (float(v) for v in theta)
    kappa = math.exp(m + 0.5 * s * s) - 1.0
    return MertonParams.physical(c / dt + 0.5 * sigma ** 2 + lam * kappa, sigma, lam, m, s)


def default_bounds(dt: float) -> dict:
    """The fit's bounds (UNCALIBRATED inputs; override per call). sigma >= 1 % a year, s >= 0.2 % a jump,
    lam <= one jump per step on average."""
    return {"sigma_min": 0.01, "s_min": 0.002, "lam_max": 1.0 / dt, "sigma_max": 3.0, "s_max": 0.5, "m_abs_max": 0.5}


def confidence(n: int, expected_jumps: float) -> str:
    """Small samples are downgraded: NOT ENOUGH DATA below 60 returns; LOW below 500 returns or 10 expected jumps;
    MEDIUM below 2,000 returns or 30 expected jumps; else HIGH."""
    if n < 60:
        return "NOT ENOUGH DATA"
    if n < 500 or expected_jumps < 10:
        return "LOW"
    if n < 2000 or expected_jumps < 30:
        return "MEDIUM"
    return "HIGH"


def threshold_jumps(x: np.ndarray, k: float = 4.0) -> tuple[float, float, np.ndarray]:
    """(robust sd per step from bipower variation, median, jump mask): a return beyond ``k`` robust sd from the median
    is a jump (Barndorff-Nielsen and Shephard 2004; Mancini 2009). ``x`` is a clean 1-d array of at least 2 returns."""
    bv = (math.pi / 2.0) * float(np.mean(np.abs(x[1:]) * np.abs(x[:-1])))
    sd = math.sqrt(max(bv, 1e-18))
    med = float(np.median(x))
    return sd, med, np.abs(x - med) > k * sd


def fit_threshold(returns: Sequence[float], dt: float, k: float = 4.0) -> dict:
    """Threshold estimator (bipower diffusion variance, |r - median| > k sd counted as a jump)."""
    x = _clean(returns)
    n = len(x)
    if n < 20:
        return {"method": "threshold", "state": "NOT ENOUGH DATA", "n": n}
    sd, med, jump = threshold_jumps(x, k)
    cont = x[~jump]
    c = float(cont.mean()) if cont.size else med
    sigma = float(cont.std(ddof=1) / math.sqrt(dt)) if cont.size > 1 else sd / math.sqrt(dt)
    nj = int(jump.sum())
    sizes = x[jump] - c
    lam = nj / (n * dt)
    m = float(sizes.mean()) if nj else 0.0
    s = float(sizes.std(ddof=1)) if nj > 1 else 0.0
    p = _to_params((c, sigma, lam, m, s), dt)
    return {"method": "threshold", "state": "OK", "n": n, "jumps_found": nj, "k": k, "params": asdict(p),
            "loglik": float(log_density(x, p, dt).sum()) if s > 0 or nj == 0 else None}


def _fit_once(x: np.ndarray, dt: float, b: dict, starts: list[tuple]) -> tuple[np.ndarray, float, list[str], bool]:
    from scipy.optimize import minimize
    sd = float(x.std()) or 1e-4
    lo = [-10 * sd - abs(float(x.mean())), b["sigma_min"], 0.0, -b["m_abs_max"], b["s_min"]]
    hi = [10 * sd + abs(float(x.mean())), b["sigma_max"], b["lam_max"], b["m_abs_max"], b["s_max"]]

    def nll(t):
        v = _mix_logpdf(x, t[0], t[1] ** 2 * dt, t[2] * dt, t[3], t[4])
        return -float(v.sum()) if np.all(np.isfinite(v)) else 1e300
    best = None
    for st in starts:
        st = np.clip(np.asarray(st, dtype=float), lo, hi)
        res = minimize(nll, st, method="L-BFGS-B", bounds=list(zip(lo, hi)))
        if best is None or res.fun < best[1]:
            best = (res.x, float(res.fun), bool(res.success))
    theta = best[0]
    near = lambda v, edge: abs(v - edge) <= 1e-6 * max(1.0, abs(edge))
    hits = [name for name, v, edge in (("sigma", theta[1], lo[1]), ("sigma", theta[1], hi[1]), ("lam", theta[2], hi[2]),
                                       ("s", theta[4], lo[4]), ("s", theta[4], hi[4]), ("m", theta[3], lo[3]),
                                       ("m", theta[3], hi[3])) if near(v, edge)]
    if "s" in hits and theta[2] * dt * len(x) < 1:
        hits.remove("s")        # no jumps: the jump size is not used, its bound says nothing
    return theta, -best[1], hits, best[2]


def _starts(x: np.ndarray, dt: float, b: dict) -> list[tuple]:
    th = fit_threshold(x, dt)
    sd = float(x.std()) or 1e-4
    out = []
    if th.get("state") == "OK":
        p = th["params"]
        out.append((float(np.median(x)), p["sigma"], max(p["lam"], 1.0), p["m"], max(p["s"], 2 * b["s_min"], sd)))
    for lam in (2.0, 10.0, 40.0):
        out.append((float(x.mean()), 0.8 * sd / math.sqrt(dt), min(lam, b["lam_max"]), 0.0, 3 * sd))
    return out


def fit_mle(returns: Sequence[float], dt: float, *, bounds: dict | None = None, bootstrap: int = 0, seed: int = 0,
            level: float = 0.90) -> dict:
    """Bounded maximum likelihood of the P law from log returns sampled every ``dt`` years, with ``bootstrap``
    parametric-bootstrap refits for ``level`` intervals. Returns params (P measure), loglik, AIC, BIC, bound hits,
    intervals, the confidence word and the n behind it. Label MODEL; state UNCALIBRATED until validated."""
    t0 = time.monotonic()
    x = _clean(returns)
    n = len(x)
    if n < 60:
        return {"method": "mle", "state": "NOT ENOUGH DATA", "n": n, "label": "MODEL", "confidence": "NOT ENOUGH DATA"}
    b = {**default_bounds(dt), **(bounds or {})}
    theta, ll, hits, converged = _fit_once(x, dt, b, _starts(x, dt, b))
    p = _to_params(theta, dt)
    out = {"method": "mle", "state": "OK", "label": "MODEL", "validation": "UNCALIBRATED", "n": n, "dt": dt,
           "params": asdict(p), "loglik": ll, "aic": 2 * 5 - 2 * ll, "bic": 5 * math.log(n) - 2 * ll,
           "bounds": b, "bounds_hit": hits, "converged": converged, "expected_jumps": p.lam * n * dt,
           "confidence": confidence(n, p.lam * n * dt)}
    if bootstrap:
        rows = []
        for g, _ in path_blocks(seed, int(bootstrap), block=1):
            sim = _simulate_returns(p, dt, n, g)
            th, _, _, _ = _fit_once(sim, dt, b, [tuple(theta)] + _starts(sim, dt, b)[:1])
            q = _to_params(th, dt)
            rows.append((q.mu, q.sigma, q.lam, q.m, q.s))
        arr = np.asarray(rows)
        a = (1 - level) / 2
        out["intervals"] = {k: [float(np.quantile(arr[:, i], a)), float(np.quantile(arr[:, i], 1 - a))]
                            for i, k in enumerate(("mu", "sigma", "lam", "m", "s"))}
        out["interval_level"] = level
        out["bootstrap_refits"] = int(bootstrap)
        lam_lo, lam_hi = out["intervals"]["lam"]
        s_lo, s_hi = out["intervals"]["s"]
        out["identified"] = not (lam_lo <= 0.05 * max(p.lam, 1e-9) or s_hi > 4 * max(s_lo, b["s_min"]))
        if not out["identified"]:
            out["note"] = "jump rate and jump size are not well separated in this sample"
            if out["confidence"] in ("HIGH", "MEDIUM"):
                out["confidence"] = "LOW"
    if hits and out["confidence"] in ("HIGH", "MEDIUM"):
        out["confidence"] = "LOW"
    out["seconds"] = round(time.monotonic() - t0, 3)
    return out


def _simulate_returns(p: MertonParams, dt: float, n: int, g) -> np.ndarray:
    k = g.poisson(p.lam * dt, size=n)
    return p.log_drift(dt) + k * p.m + np.sqrt(p.sigma ** 2 * dt + k * p.s ** 2) * g.standard_normal(n)


def simulate_returns(p: MertonParams, dt: float, n: int, seed: int) -> np.ndarray:
    """``n`` exact log returns over ``dt`` (any measure; for estimation tests and the tail table)."""
    return _simulate_returns(p, dt, n, generator(seed))


# ── overnight / intraday split ──────────────────────────────────────────────────────────────────────────────
def split_returns(bars: Sequence[dict]) -> dict:
    """From day bars in date order with ``open`` and ``close``: close-to-close, overnight ln(open_t / close_t-1) and
    intraday ln(close_t / open_t) log returns. Rows without a positive open give close-to-close only."""
    rows = [b for b in bars if b.get("close") and float(b["close"]) > 0]
    cc, on, intra = [], [], []
    for prev, cur in zip(rows, rows[1:]):
        cc.append(math.log(float(cur["close"]) / float(prev["close"])))
        o = cur.get("open")
        if o and float(o) > 0:
            on.append(math.log(float(o) / float(prev["close"])))
            intra.append(math.log(float(cur["close"]) / float(o)))
    return {"close_to_close": cc, "overnight": on, "intraday": intra}


def calibrate(bars: Sequence[dict], *, dt: float = 1.0 / TRADING_DAYS, bootstrap: int = 0, seed: int = 0,
              bounds: dict | None = None) -> dict:
    """P fits of close-to-close returns and, where opens exist, of overnight and intraday returns separately (each a
    once-a-session series, rates per year), with both estimators and the GBM comparison."""
    parts = split_returns(bars)
    out = {"label": "MODEL", "measure": "P", "basis": "from past returns", "parts": {}}
    for name, x in parts.items():
        if name != "close_to_close" and len(x) < 60:
            out["parts"][name] = {"state": "NOT ENOUGH DATA", "n": len(x)}
            continue
        mle = fit_mle(x, dt, bounds=bounds, bootstrap=bootstrap, seed=seed)
        out["parts"][name] = {"mle": mle, "threshold": fit_threshold(x, dt),
                              "against_gbm": compare_with_gbm(x, mle, dt) if mle.get("state") == "OK" else None}
    return out


# ── comparison with GBM and the empirical tails ─────────────────────────────────────────────────────────────
def compare_with_gbm(returns: Sequence[float], fit: dict, dt: float, ks: Sequence[float] = (3.0, 4.0, 5.0)) -> dict:
    """GBM (normal MLE) against the Merton fit: log-likelihoods, AIC, BIC, the LR statistic (its chi-square p does not
    apply: parameters vanish under lam = 0; use a parametric bootstrap for a p), and the tail table: observed counts of
    |return - mean| beyond k sample sd against the GBM and Merton expected counts. Verdict words only."""
    x = _clean(returns)
    n = len(x)
    if n < 60 or fit.get("state") != "OK":
        return {"verdict": "not enough data", "n": n}
    from scipy.stats import norm
    mu, sd = float(x.mean()), float(x.std())
    ll_g = float(norm.logpdf(x, mu, sd).sum())
    p = MertonParams(**fit["params"])
    ll_m = float(fit["loglik"])
    table = []
    for k in ks:
        obs = int((np.abs(x - mu) > k * sd).sum())
        e_g = n * 2 * float(norm.sf(k))
        e_m = n * mixture_tail(p, dt, mu - k * sd, mu + k * sd)
        table.append({"k_sd": k, "observed": obs, "expected_gbm": round(e_g, 2), "expected_merton": round(e_m, 2)})
    bic_g, bic_m = 2 * math.log(n) - 2 * ll_g, float(fit["bic"])
    if n < 250:
        verdict = "not enough data"
    elif bic_g - bic_m > 10:
        verdict = "jumps fit the tail better"
    else:
        verdict = "jumps add nothing here"
    return {"n": n, "gbm_loglik": ll_g, "merton_loglik": ll_m, "lr_stat": 2 * (ll_m - ll_g),
            "gbm_aic": 4 - 2 * ll_g, "merton_aic": float(fit["aic"]), "gbm_bic": bic_g, "merton_bic": bic_m,
            "tail_table": table, "verdict": verdict, "label": "MODEL"}
