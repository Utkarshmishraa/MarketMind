"""Session-clustered bootstrap of mean R (moved from strategy_lab/replay.py for T-1244, unchanged maths): the one
interval used by the S01-S03 replay and the user-strategy night replay. Pure Python; imports nothing of the engine."""
from __future__ import annotations

import random
from collections import defaultdict
from statistics import mean
from typing import Iterable, Optional


def bootstrap_ci(trades: Iterable, samples: int = 2000, seed: int = 7) -> tuple[Optional[float], Optional[float]]:
    """95% interval of the mean R, resampling whole sessions; ``trades`` need ``.session`` and ``.r``."""
    by_session = defaultdict(list)
    for t in trades:
        by_session[t.session].append(t.r)
    keys = list(by_session)
    if len(keys) < 2:
        return None, None
    rnd = random.Random(seed)
    means = []
    for _ in range(samples):
        pick = [r for k in (rnd.choice(keys) for _ in keys) for r in by_session[k]]
        means.append(mean(pick))
    means.sort()
    return round(means[int(0.025 * samples)], 4), round(means[int(0.975 * samples) - 1], 4)


# ── Deflated Sharpe Ratio (T-1155 / MASTER-SPEC 11.7; report only, never a gate) ─────────────────────────────────
# Bailey, D. H. & Lopez de Prado, M. (2014), "The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest
# Overfitting and Non-Normality", Journal of Portfolio Management 40(5), 94-107, doi:10.3905/jpm.2014.40.5.094.
EULER_GAMMA = 0.5772156649015329


def expected_max_sharpe(trials: int, sharpe_variance: float) -> float:
    """SR0: the expected maximum Sharpe ratio of ``trials`` independent unskilled trials whose Sharpe estimates have
    variance ``sharpe_variance`` (Bailey & Lopez de Prado 2014, eq. 2 in the paper's notation):
    sqrt(V) * ((1 - g) * Z^-1(1 - 1/N) + g * Z^-1(1 - 1/(N e))). One trial selects nothing: SR0 = 0."""
    from math import e, sqrt
    from statistics import NormalDist
    if trials <= 1:
        return 0.0
    z = NormalDist().inv_cdf
    return sqrt(sharpe_variance) * ((1 - EULER_GAMMA) * z(1 - 1 / trials) + EULER_GAMMA * z(1 - 1 / (trials * e)))


def deflated_sharpe(sharpe: float, observations: int, skew: float, kurtosis: float, trials: int,
                    sharpe_variance: float) -> dict:
    """DSR = PSR(SR0) = Phi((SR - SR0) * sqrt(T - 1) / sqrt(1 - g3 * SR + (g4 - 1) / 4 * SR^2)), all quantities in the
    same (non-annualised) unit as ``sharpe``; ``kurtosis`` is the raw (non-excess) fourth moment ratio. The paper's
    worked example (SR 2.5/sqrt(250), T 1250, skew -3, kurtosis 10, N 100, V 0.5/250) gives 0.9004."""
    from math import sqrt
    from statistics import NormalDist
    sr0 = expected_max_sharpe(trials, sharpe_variance)
    denom = 1 - skew * sharpe + (kurtosis - 1) / 4 * sharpe ** 2
    if observations < 2 or denom <= 0:
        return {"state": "UNAVAILABLE", "reason": "too few observations or degenerate moments", "trials": trials}
    z = (sharpe - sr0) * sqrt(observations - 1) / sqrt(denom)
    return {"state": "OK", "dsr": round(NormalDist().cdf(z), 4), "sharpe": round(sharpe, 4), "sr0": round(sr0, 4),
            "observations": observations, "skew": round(skew, 4), "kurtosis": round(kurtosis, 4), "trials": trials,
            "sharpe_variance": round(sharpe_variance, 6)}


def deflated_sharpe_from_returns(returns: list[float], trials: int, sharpe_variance: float) -> dict:
    """DSR of one return series: SR = mean / sample sd (ddof 1); skew and kurtosis are the population moment ratios
    m3 / m2^1.5 and m4 / m2^2 (as in the paper's PSR)."""
    from statistics import mean, stdev
    n = len(returns)
    if n < 3:
        return {"state": "UNAVAILABLE", "reason": f"{n} observations (needs 3)", "trials": trials}
    mu, sd = mean(returns), stdev(returns)
    m2 = sum((r - mu) ** 2 for r in returns) / n
    if sd <= 0 or m2 <= 0:
        return {"state": "UNAVAILABLE", "reason": "returns do not vary", "trials": trials}
    m3 = sum((r - mu) ** 3 for r in returns) / n
    m4 = sum((r - mu) ** 4 for r in returns) / n
    return deflated_sharpe(mu / sd, n, m3 / m2 ** 1.5, m4 / m2 ** 2, trials, sharpe_variance)
