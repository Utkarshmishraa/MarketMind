"""Out-of-sample R-squared of a simple, pre-registered model of a trade outcome on ONE pre-entry feature. RESEARCH ONLY, SIMULATED.

Owner, 19 Nov 2026: "check R-squared instead of r ... it must be included in this backtest". The question each reading answers: does a
feature known BEFORE the entry predict the trade's outcome on trades the model has not seen? ``r`` (the in-sample Pearson correlation)
cannot say that: it is a full-sample fit, it is blind to a fit that fails out of sample, and a tiny r on many trades is "significant".
The out-of-sample R-squared (R2_oos) is the share of the benchmark's squared error the model removes on unseen trades, and it is NEGATIVE
when the feature only fits noise (Campbell and Thompson 2008, Rev. Financial Studies 21(4):1509-1531, doi:10.1093/rfs/hhm055).

Pre-registered design (every constant below is a project choice: UNCALIBRATED, fixed before any result was read):
* targets: ``net_r`` (net R multiple after costs, clipped to [R_CLIP_LOW, R_CLIP_HIGH] so a gap fill cannot own the squared error) and
  ``win`` (net R > 0);
* models: one numeric feature -> OLS on the training-fold z-score (clipped at +-Z_CLIP) for ``net_r``, ridge logistic for ``win``;
  one categorical feature -> training-fold group means shrunk toward the grand mean with ``SHRINK_K`` pseudo-trades (a group with fewer
  than ``MIN_GROUP`` training trades takes the grand mean); the joint model = ridge on every numeric feature;
* benchmark: the training-fold mean (net_r) or base rate (win): the expanding historical mean, no look-ahead;
* walk-forward: sessions sorted; the first ``INITIAL_TRAIN`` fraction trains only; the rest is cut into ``N_FOLDS`` consecutive test
  blocks; a block trains on every trade whose session ends ``EMBARGO_SESSIONS`` or more sessions before the block starts (trades held up
  to 10 sessions overlap their labels, so the embargo removes the leak); R2_oos pools every test trade;
* uncertainty: the session-clustered stationary bootstrap of the pooled ratio (``backtest.quant.resample``, the one bootstrap), and the
  Clark and West (2007, J. Econometrics 138(1):291-311, doi:10.1016/j.jeconom.2006.05.023) adjusted MSPE test for the nested comparison,
  its standard error clustered by session; p one-sided (H0: R2_oos <= 0);
* multiple testing: Benjamini-Hochberg q (Benjamini and Hochberg 1995, JRSS B 57(1):289-300) and the dependence-proof Benjamini-
  Yekutieli q (``search_correction.benjamini_yekutieli``) over EVERY feature x target read of the study (``study``);
* in-sample r, r2 and the naive t are reported beside it, and ``flipped`` names a feature that "looks good" in sample (|t_cluster| >= 2) but
  has R2_oos <= 0: the features that only look good in sample.

No verdict below ``MIN_TRADES`` trades or ``MIN_SESSIONS`` sessions: such a read says INSUFFICIENT_SAMPLE and carries no figure.
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from backtest.quant import resample
from backtest.research.search_correction import benjamini_yekutieli

R_CLIP_LOW, R_CLIP_HIGH = -3.0, 5.0   # UNCALIBRATED: bounds the squared error of one gap fill or one runner
Z_CLIP = 3.0                         # UNCALIBRATED: a numeric feature is clipped at +-3 training standard deviations
RIDGE = 1.0                          # UNCALIBRATED: ridge penalty in pseudo-trades on the standardised joint model and the logistic
SHRINK_K = 30.0                      # UNCALIBRATED: pseudo-trades pulling a group mean to the grand mean
MIN_GROUP = 30                       # UNCALIBRATED: fewer training trades in a group -> the grand mean
N_FOLDS = 6
INITIAL_TRAIN = 0.4
EMBARGO_SESSIONS = 10
MIN_TRADES = 300                     # UNCALIBRATED: below this no verdict
MIN_SESSIONS = 60                    # UNCALIBRATED
REPS = 500
SEED = 20261119
FDR_Q = 0.10
IN_SAMPLE_T = 2.0
LABEL = ("Out-of-sample R-squared of a pre-registered one-feature model, walk-forward with an embargo, session-clustered bootstrap "
         "interval, Clark-West one-sided p, Benjamini-Hochberg and Benjamini-Yekutieli q over every read; RESEARCH, UNCALIBRATED, "
         "measured on N trades; never a gate, a size or an alert")


def clip_r(values: Sequence[float]) -> np.ndarray:
    return np.clip(np.asarray(values, dtype=float), R_CLIP_LOW, R_CLIP_HIGH)


# ── folds ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def walk_forward(session_rank: np.ndarray, n_folds: int = N_FOLDS, initial_train: float = INITIAL_TRAIN,
                 embargo: int = EMBARGO_SESSIONS) -> list[tuple[np.ndarray, np.ndarray]]:
    """[(train_index, test_index)] over trades whose ``session_rank`` is the 0-based rank of the trade's session among the study's
    sessions. The test blocks split the sessions after the initial training span into ``n_folds`` consecutive, equal-sized groups."""
    rank = np.asarray(session_rank, dtype=int)
    count = int(rank.max()) + 1 if len(rank) else 0
    first = int(math.floor(count * initial_train))
    if count < 4 or first < 1 or count - first < n_folds:
        return []
    edges = np.linspace(first, count, n_folds + 1).round().astype(int)
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        test = np.flatnonzero((rank >= lo) & (rank < hi))
        train = np.flatnonzero(rank < lo - embargo)
        if len(test) and len(train):
            out.append((train, test))
    return out


# ── models (each: fit on train, predict test) ─────────────────────────────────────────────────────────────────────

def _standardise(train: np.ndarray, test: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    mu = np.nanmean(train, axis=0)
    sd = np.nanstd(train, axis=0)
    sd = np.where(sd > 0, sd, 1.0)
    fill = lambda a: np.where(np.isfinite(a), a, mu)   # a missing value takes the training mean (z = 0)
    z = lambda a: np.clip((fill(a) - mu) / sd, -Z_CLIP, Z_CLIP)
    return z(train), z(test)


def fit_predict_linear(x_train: np.ndarray, y_train: np.ndarray, x_test: np.ndarray, ridge: float = 0.0) -> np.ndarray:
    """OLS (ridge penalty ``ridge`` pseudo-trades on the slopes) on training-fold z-scores; the prediction on the test fold."""
    a, b = _standardise(np.atleast_2d(x_train.T).T if x_train.ndim == 1 else x_train, np.atleast_2d(x_test.T).T if x_test.ndim == 1 else x_test)
    design = np.column_stack([np.ones(len(a)), a])
    penalty = np.diag([0.0] + [ridge] * a.shape[1])
    beta = np.linalg.solve(design.T @ design + penalty, design.T @ y_train)
    return np.column_stack([np.ones(len(b)), b]) @ beta


def fit_predict_groups(c_train: np.ndarray, y_train: np.ndarray, c_test: np.ndarray) -> np.ndarray:
    """Shrunk training-fold group means: (sum_g + K mu) / (n_g + K); a group with < MIN_GROUP training trades, or unseen: mu."""
    mu = float(np.mean(y_train))
    table: dict = {}
    for key in set(c_train.tolist()):
        mask = c_train == key
        n = int(mask.sum())
        table[key] = (float(y_train[mask].sum()) + SHRINK_K * mu) / (n + SHRINK_K) if n >= MIN_GROUP else mu
    return np.array([table.get(k, mu) for k in c_test.tolist()], dtype=float)


def fit_predict_logistic(x_train: np.ndarray, y_train: np.ndarray, x_test: np.ndarray, iterations: int = 25) -> np.ndarray:
    """Ridge logistic regression by Newton steps on training z-scores; P(win) on the test fold."""
    a, b = _standardise(np.atleast_2d(x_train.T).T if x_train.ndim == 1 else x_train, np.atleast_2d(x_test.T).T if x_test.ndim == 1 else x_test)
    design = np.column_stack([np.ones(len(a)), a])
    beta = np.zeros(design.shape[1])
    beta[0] = math.log(max(min(float(y_train.mean()), 1 - 1e-6), 1e-6) / (1 - max(min(float(y_train.mean()), 1 - 1e-6), 1e-6)))
    penalty = np.diag([0.0] + [RIDGE] * a.shape[1])
    for _ in range(iterations):
        p = 1.0 / (1.0 + np.exp(-np.clip(design @ beta, -30, 30)))
        w = np.clip(p * (1 - p), 1e-6, None)
        grad = design.T @ (y_train - p) - penalty @ beta
        hess = design.T @ (design * w[:, None]) + penalty
        step = np.linalg.solve(hess, grad)
        beta += step
        if float(np.max(np.abs(step))) < 1e-8:
            break
    return 1.0 / (1.0 + np.exp(-np.clip(np.column_stack([np.ones(len(b)), b]) @ beta, -30, 30)))


# ── scoring ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _normal_sf(t: float) -> float:
    return 0.5 * math.erfc(t / math.sqrt(2.0))


def clustered_mean_t(values: np.ndarray, clusters: np.ndarray) -> float | None:
    """t of the mean of ``values`` with the standard error clustered by ``clusters`` (sessions)."""
    n = len(values)
    if n < 3:
        return None
    mu = float(values.mean())
    keys, inverse = np.unique(clusters, return_inverse=True)
    sums = np.bincount(inverse, weights=values - mu)
    se = math.sqrt(float((sums ** 2).sum())) / n
    return mu / se if se > 0 else None


def score(y: np.ndarray, pred: np.ndarray, bench: np.ndarray, sessions: np.ndarray, *, reps: int = REPS, seed: int = SEED) -> dict:
    """R2_oos = 1 - sum (y - pred)^2 / sum (y - bench)^2 over the pooled test trades, its session-clustered bootstrap 95 % interval, the
    Clark-West t and one-sided p, and the out-of-sample correlation of pred with y (r_oos) beside it."""
    e_m, e_b = (y - pred) ** 2, (y - bench) ** 2
    denominator = float(e_b.sum())
    if denominator <= 0:
        return {"r2_oos": None, "ci_low": None, "ci_high": None, "cw_t": None, "p": None, "r_oos": None}
    r2 = 1.0 - float(e_m.sum()) / denominator
    adj = e_b - (e_m - (bench - pred) ** 2)   # Clark-West adjusted loss difference
    t = clustered_mean_t(adj, sessions)
    pooled = [resample.cluster_means(v, sessions, reps=reps, seed=seed)[0] for v in (e_m, e_b)]
    boot = 1.0 - pooled[0] / pooled[1]
    lo, hi = (float(q) for q in np.quantile(boot, [0.025, 0.975])) if len(boot) else (None, None)
    spread = float(np.std(pred))
    r_oos = float(np.corrcoef(pred, y)[0, 1]) if spread > 1e-12 and float(np.std(y)) > 0 else None
    return {"r2_oos": r2, "ci_low": lo, "ci_high": hi, "cw_t": t, "p": (_normal_sf(t) if t is not None else None), "r_oos": r_oos}


def brier_skill(y: np.ndarray, prob: np.ndarray, base: np.ndarray, sessions: np.ndarray, **kw) -> dict:
    """The win/loss analogue of R2_oos: the Brier skill 1 - Brier(model) / Brier(base rate), the same interval and test (squared error
    of a probability IS the Brier score, so ``score`` is exact)."""
    return score(y, prob, base, sessions, **kw)


def in_sample(x: np.ndarray, y: np.ndarray, sessions: np.ndarray) -> dict:
    """The full-sample fit of one numeric feature (what a naive reading uses): Pearson r, r2, the OLS slope's session-clustered t."""
    ok = np.isfinite(x) & np.isfinite(y)
    x, y, s = x[ok], y[ok], sessions[ok]
    if len(x) < 10 or float(np.std(x)) <= 0 or float(np.std(y)) <= 0:
        return {"n": int(len(x)), "r": None, "r2": None, "t_cluster": None}
    r = float(np.corrcoef(x, y)[0, 1])
    z = (x - x.mean()) / x.std()
    slope = float(np.polyfit(z, y, 1)[0])
    resid = y - (y.mean() + slope * z)
    # slope t clustered by session: sum over sessions of (z * resid) squared, scaled by the z variance (z has unit variance)
    keys, inverse = np.unique(s, return_inverse=True)
    sums = np.bincount(inverse, weights=z * resid)
    se = math.sqrt(float((sums ** 2).sum())) / len(z)
    return {"n": int(len(x)), "r": r, "r2": r * r, "t_cluster": (slope / se if se > 0 else None)}


def benjamini_hochberg(pvals: dict) -> dict:
    """{key: p} -> {key: BH-adjusted q} (Benjamini and Hochberg 1995); a key with p None counts at p = 1."""
    items = sorted(pvals.items(), key=lambda kv: (1.0 if kv[1] is None else float(kv[1]), str(kv[0])))
    m = len(items)
    out, running = {}, 1.0
    for rank in range(m, 0, -1):
        key, p = items[rank - 1]
        running = min(running, min(1.0, (1.0 if p is None else float(p)) * m / rank))
        out[key] = round(running, 6)
    return out


# ── the study of one cell ─────────────────────────────────────────────────────────────────────────────────────────

def session_ranks(sessions: Sequence[str]) -> np.ndarray:
    """0-based rank of each trade's session (ISO date strings sort as dates)."""
    order = {s: i for i, s in enumerate(sorted(set(sessions)))}
    return np.array([order[s] for s in sessions], dtype=int)


def read_feature(name: str, kind: str, x: np.ndarray, y_r: np.ndarray, y_win: np.ndarray, sessions: np.ndarray, rank: np.ndarray, *,
                 reps: int = REPS, seed: int = SEED) -> dict:
    """Both targets of one feature (``kind`` 'num' or 'cat') on the walk-forward folds -> one result row."""
    folds = walk_forward(rank)
    out = {"feature": name, "kind": kind}
    if not folds:
        return {**out, "state": "INSUFFICIENT_SAMPLE", "reason": "too few sessions for the walk-forward folds"}
    parts = {k: [] for k in ("idx", "pred_r", "bench_r", "pred_w", "bench_w")}
    for train, test in folds:
        if kind == "cat":
            pr = fit_predict_groups(x[train], y_r[train], x[test])
            pw = fit_predict_groups(x[train], y_win[train], x[test])
        else:
            xt = np.asarray(x[train], dtype=float)
            xs = np.asarray(x[test], dtype=float)
            pr = fit_predict_linear(xt, y_r[train], xs)
            pw = np.clip(fit_predict_logistic(xt, y_win[train], xs), 0.0, 1.0)
        parts["idx"].append(test)
        parts["pred_r"].append(pr)
        parts["pred_w"].append(pw)
        parts["bench_r"].append(np.full(len(test), float(y_r[train].mean())))
        parts["bench_w"].append(np.full(len(test), float(y_win[train].mean())))
    idx = np.concatenate(parts["idx"])
    s = sessions[idx]
    res_r = score(y_r[idx], np.concatenate(parts["pred_r"]), np.concatenate(parts["bench_r"]), s, reps=reps, seed=seed)
    res_w = brier_skill(y_win[idx], np.concatenate(parts["pred_w"]), np.concatenate(parts["bench_w"]), s, reps=reps, seed=seed)
    ins = in_sample(np.asarray(x, dtype=float), y_r, sessions) if kind == "num" else None
    return {**out, "state": "OK", "n_test": int(len(idx)), "folds": len(folds), "net_r": res_r, "win": res_w, "in_sample": ins}


def study(table: dict, features: dict[str, str], *, reps: int = REPS, seed: int = SEED, joint: bool = True) -> dict:
    """One cell's study. ``table``: {"net_r": [...], "session": [...], <feature>: [...]}; ``features``: {name: 'num' | 'cat'}.
    -> {"n", "sessions", "reads": [...], "joint": {...}, "state"}; below the minimum sample every read is INSUFFICIENT_SAMPLE."""
    n = len(table["net_r"])
    sessions_all = np.asarray(table["session"])
    n_sessions = len(set(sessions_all.tolist()))
    if n < MIN_TRADES or n_sessions < MIN_SESSIONS:
        return {"n": n, "sessions": n_sessions, "state": "INSUFFICIENT_SAMPLE",
                "reason": f"{n} trades over {n_sessions} sessions; the pre-registered minimum is {MIN_TRADES} trades over "
                          f"{MIN_SESSIONS} sessions: no verdict", "reads": [], "label": LABEL}
    y_r = clip_r(table["net_r"])
    y_win = (np.asarray(table["net_r"], dtype=float) > 0).astype(float)
    rank = session_ranks(sessions_all.tolist())
    reads = []
    for name, kind in features.items():
        raw = table.get(name)
        if raw is None:
            continue
        x = np.asarray(raw, dtype=float) if kind == "num" else np.asarray([str(v) for v in raw])
        if kind == "cat" and len(set(x.tolist()) - {"NA", "nan"}) < 2:
            reads.append({"feature": name, "kind": kind, "state": "NOT_AVAILABLE", "reason": "the source holds no value for these sessions"})
            continue
        if kind == "num" and (np.isfinite(x).mean() < 0.5 or float(np.nanstd(x)) <= 0):
            reads.append({"feature": name, "kind": kind, "state": "NOT_AVAILABLE",
                          "reason": "fewer than half the trades carry it, or it does not vary"})
            continue
        reads.append(read_feature(name, kind, x, y_r, y_win, sessions_all, rank, reps=reps, seed=seed))
    out = {"n": n, "sessions": n_sessions, "state": "OK", "reads": reads, "label": LABEL,
           "design": {"clip_r": [R_CLIP_LOW, R_CLIP_HIGH], "folds": N_FOLDS, "initial_train": INITIAL_TRAIN,
                      "embargo_sessions": EMBARGO_SESSIONS, "reps": reps, "seed": seed, "min_trades": MIN_TRADES}}
    if joint:
        out["joint"] = _joint(table, features, y_r, y_win, sessions_all, rank, reps, seed)
    return out


def _joint(table, features, y_r, y_win, sessions, rank, reps, seed) -> dict:
    names = [k for k, kind in features.items() if kind == "num" and table.get(k) is not None]
    cols = [np.asarray(table[k], dtype=float) for k in names]
    cols = [(k, c) for k, c in zip(names, cols) if np.isfinite(c).mean() >= 0.5 and float(np.nanstd(c)) > 0]
    folds = walk_forward(rank)
    if not cols or not folds:
        return {"state": "NOT_AVAILABLE"}
    x = np.column_stack([c for _, c in cols])
    parts = {k: [] for k in ("idx", "pr", "br", "pw", "bw")}
    for train, test in folds:
        parts["idx"].append(test)
        parts["pr"].append(fit_predict_linear(x[train], y_r[train], x[test], ridge=RIDGE))
        parts["pw"].append(np.clip(fit_predict_logistic(x[train], y_win[train], x[test]), 0.0, 1.0))
        parts["br"].append(np.full(len(test), float(y_r[train].mean())))
        parts["bw"].append(np.full(len(test), float(y_win[train].mean())))
    idx = np.concatenate(parts["idx"])
    s = sessions[idx]
    return {"state": "OK", "features": [k for k, _ in cols], "n_test": int(len(idx)),
            "net_r": score(y_r[idx], np.concatenate(parts["pr"]), np.concatenate(parts["br"]), s, reps=reps, seed=seed),
            "win": brier_skill(y_win[idx], np.concatenate(parts["pw"]), np.concatenate(parts["bw"]), s, reps=reps, seed=seed)}


def correct(cells: dict[str, dict], q: float = FDR_Q) -> dict[str, dict]:
    """Add the multiple-testing columns to every read of every cell in ``cells`` ({cell name: study}); the family of tests is EVERY
    scored read (cell x feature x target). Per read: ``q_bh`` / ``q_by`` (net_r and win), ``positive_after_fdr`` (R2_oos > 0 and
    q_bh <= q) and ``flipped`` (in-sample |t_cluster| >= 2 but R2_oos <= 0: a feature that only looks good in sample)."""
    pvals: dict = {}
    for cell, st in cells.items():
        for read in st.get("reads", []):
            if read.get("state") != "OK":
                continue
            for target in ("net_r", "win"):
                pvals[(cell, read["feature"], target)] = read[target]["p"]
    bh, by = benjamini_hochberg(pvals), benjamini_yekutieli(pvals)
    for cell, st in cells.items():
        for read in st.get("reads", []):
            if read.get("state") != "OK":
                continue
            for target in ("net_r", "win"):
                key = (cell, read["feature"], target)
                read[target]["q_bh"], read[target]["q_by"] = bh[key], by[key]
                r2 = read[target]["r2_oos"]
                read[target]["positive_after_fdr"] = bool(r2 is not None and r2 > 0 and bh[key] <= q)
            ins = read.get("in_sample")
            t_is = ins.get("t_cluster") if ins else None
            read["flipped"] = bool(t_is is not None and abs(t_is) >= IN_SAMPLE_T
                                   and (read["net_r"]["r2_oos"] is None or read["net_r"]["r2_oos"] <= 0))
    return {"tests": len(pvals), "q": q}
