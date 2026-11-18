"""Session-clustered bootstrap interval of mean R used by the S01-S03 replay and the user-strategy night replay (T-1244);
its resampling is the one research bootstrap, backtest.quant.resample.cluster_means (imported on call)."""
from __future__ import annotations

from typing import Iterable, Optional


def bootstrap_ci(trades: Iterable, samples: int = 2000, seed: int = 7) -> tuple[Optional[float], Optional[float]]:
    """95% interval of the mean R, resampling whole sessions; ``trades`` need ``.session`` and ``.r``."""
    pairs = [(t.session, t.r) for t in trades]
    if len({str(s) for s, _ in pairs}) < 2:
        return None, None
    from backtest.quant.resample import cluster_means   # the one bootstrap (audit 16 Nov 2026, F4)
    draws, _ = cluster_means([r for _, r in pairs], [s for s, _ in pairs], reps=int(samples), seed=seed)
    means = sorted(float(m) for m in draws)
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


def return_moments(returns: list[float]) -> dict | None:
    """The DSR inputs of one return series (the one copy, T-4127): {"sharpe": mean / sample sd (ddof 1), "n",
    "skew": m3 / m2^1.5, "kurtosis": m4 / m2^2 (raw, non-excess; population moment ratios as in the paper's PSR)}.
    None with fewer than 3 observations or no spread."""
    n = len(returns)
    if n < 3:
        return None
    mu = sum(returns) / n
    m2 = sum((r - mu) ** 2 for r in returns) / n
    if m2 <= 0:
        return None
    sd = (m2 * n / (n - 1)) ** 0.5
    m3 = sum((r - mu) ** 3 for r in returns) / n
    m4 = sum((r - mu) ** 4 for r in returns) / n
    return {"sharpe": mu / sd, "n": n, "skew": m3 / m2 ** 1.5, "kurtosis": m4 / m2 ** 2}


def deflated_sharpe_from_returns(returns: list[float], trials: int, sharpe_variance: float) -> dict:
    """DSR of one return series, its moments from :func:`return_moments`."""
    got = return_moments(returns)
    if got is None:
        return {"state": "UNAVAILABLE", "trials": trials,
                "reason": f"{len(returns)} observations (needs 3)" if len(returns) < 3 else "returns do not vary"}
    return deflated_sharpe(got["sharpe"], got["n"], got["skew"], got["kurtosis"], trials, sharpe_variance)


def _average_ranks(values: list[float]) -> list[float]:
    """1-based ranks, lowest value 1, ties sharing their average rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def pbo_cscv(matrix: dict[str, dict[str, float]], max_groups: int, blocks: list[str] | None = None) -> dict:
    """Probability of backtest overfitting by combinatorially symmetric cross-validation (Bailey, Borwein, Lopez de
    Prado, Zhu 2017, "The probability of backtest overfitting", J. Computational Finance 20(4)).

    ``matrix``: trial -> {block: performance} (one value per time block, e.g. a month's mean session R). ``blocks``:
    the time blocks judged (default: every block any trial has); a trial lacking one of them is left out and counted
    (``left_out``), never padded. The blocks, in order, are cut into S contiguous
    groups (S even, at most ``max_groups``); for each of the C(S, S/2) choices of S/2 groups as in-sample, the trial
    with the best in-sample mean is ranked out of sample: w = rank / (N + 1), logit = ln(w / (1 - w)). PBO is the
    share of splits whose logit is <= 0 (the in-sample best is at or below the out-of-sample median). Report only."""
    from itertools import combinations
    from math import log

    if not matrix:
        return {"state": "UNAVAILABLE", "reason": "no trial has per-block results", "trials": 0}
    blocks = sorted(set(blocks) if blocks is not None else set().union(*(set(v) for v in matrix.values())))
    trials = sorted(k for k, v in matrix.items() if set(v) >= set(blocks))
    left_out = len(matrix) - len(trials)
    groups = min(int(max_groups), len(blocks)) // 2 * 2
    if len(trials) < 2 or groups < 2:
        return {"state": "UNAVAILABLE", "trials": len(trials), "blocks": len(blocks), "left_out": left_out,
                "reason": f"needs 2 trials and 2 common blocks ({len(trials)} trials, {len(blocks)} blocks)"}
    size, extra = divmod(len(blocks), groups)
    cut, start = [], 0
    for g in range(groups):          # contiguous groups, the first ``extra`` one block larger
        end = start + size + (1 if g < extra else 0)
        cut.append(blocks[start:end])
        start = end
    sums = {t: [sum(matrix[t][b] for b in grp) for grp in cut] for t in trials}
    counts = [len(grp) for grp in cut]
    logits = []
    for chosen in combinations(range(groups), groups // 2):
        rest = [g for g in range(groups) if g not in chosen]
        ins = [sum(sums[t][g] for g in chosen) / sum(counts[g] for g in chosen) for t in trials]
        outs = [sum(sums[t][g] for g in rest) / sum(counts[g] for g in rest) for t in trials]
        best = max(range(len(trials)), key=lambda i: (ins[i], -i))      # ties: the first trial in sorted order
        w = _average_ranks(outs)[best] / (len(trials) + 1)
        logits.append(log(w / (1 - w)))
    pbo = sum(1 for x in logits if x <= 0) / len(logits)
    return {"state": "OK", "pbo": round(pbo, 4), "splits": len(logits), "groups": groups, "blocks": len(blocks),
            "from_block": blocks[0], "to_block": blocks[-1], "trials": len(trials), "left_out": left_out,
            "median_logit": round(sorted(logits)[len(logits) // 2], 4), "metric": "mean of block values"}
