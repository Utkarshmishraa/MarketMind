"""Interpretable selection model (T-184): L2 logistic regression on standardised as-of features (numpy only)
plus expected value after costs.

P(T1 before stop) comes from the logistic model. Expected value per idea (1 lot, rupees, after costs):
    EV = p × avg_win − (1 − p) × avg_loss
with avg_win = mean net_rupees of training rows labelled 1 and avg_loss = −mean net_rupees of training rows
labelled 0 (both estimated on the training fold only). Standardisation means, scales and missing-value fills
are also fitted on the training fold only. Gradient boosting is not offered: sklearn is not installed.
"""
from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field

import numpy as np


@dataclass
class SelectionModel:
    features: list[str]
    mean: np.ndarray
    scale: np.ndarray
    coef: np.ndarray            # on standardised features
    intercept: float
    avg_win: float
    avg_loss: float
    train_rows: int
    train_positive_rate: float
    dropped: list[str] = field(default_factory=list)   # constant or entirely missing in training

    def matrix(self, rows: list[dict]) -> np.ndarray:
        raw = _raw(rows, self.features)
        raw = np.where(np.isnan(raw), self.mean, raw)       # missing -> training mean (0 after scaling)
        return (raw - self.mean) / self.scale

    def probability(self, rows: list[dict]) -> np.ndarray:
        return _sigmoid(self.matrix(rows) @ self.coef + self.intercept)

    def expected_value(self, p: np.ndarray) -> np.ndarray:
        return p * self.avg_win - (1 - p) * self.avg_loss

    def explain(self) -> list[dict]:
        """Coefficients per standard deviation of each feature, largest effect first."""
        rows = [{"feature": f, "coef_per_sd": round(float(c), 4), "train_mean": round(float(m), 4),
                 "train_sd": round(float(s), 4)} for f, c, m, s in zip(self.features, self.coef, self.mean, self.scale)
                if f not in self.dropped]
        return sorted(rows, key=lambda r: -abs(r["coef_per_sd"]))


def _raw(rows: list[dict], features: list[str]) -> np.ndarray:
    def number(value):
        if value is None or isinstance(value, str):
            return np.nan
        try:
            return float(value)
        except (TypeError, ValueError):
            return np.nan
    return np.array([[number(r.get(f)) for f in features] for r in rows], dtype=float).reshape(len(rows), len(features))


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(z, -35, 35)))


def fit(rows: list[dict], features: list[str], config: dict) -> SelectionModel:
    """Newton-Raphson (IRLS) for L2-penalised logistic regression; intercept unpenalised."""
    cfg = config["model"]
    y = np.array([float(r["label"]) for r in rows])
    raw = _raw(rows, features)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)       # all-missing column -> NaN mean, handled below
        mean = np.nanmean(raw, axis=0) if len(rows) else np.zeros(len(features))
    mean = np.where(np.isnan(mean), 0.0, mean)
    filled = np.where(np.isnan(raw), mean, raw)
    scale = filled.std(axis=0) if len(rows) else np.ones(len(features))
    dropped = [f for f, s in zip(features, scale) if not s > 1e-12]
    scale = np.where(scale > 1e-12, scale, 1.0)
    x = (filled - mean) / scale
    x[:, [features.index(f) for f in dropped]] = 0.0
    design = np.hstack([np.ones((len(rows), 1)), x])
    penalty = np.eye(design.shape[1]) * cfg["l2"]
    penalty[0, 0] = 0.0
    beta = np.zeros(design.shape[1])
    rate = float(y.mean()) if len(y) else 0.5
    beta[0] = math.log(max(rate, 1e-6) / max(1 - rate, 1e-6))
    for _ in range(cfg["max_iter"]):
        p = _sigmoid(design @ beta)
        gradient = design.T @ (p - y) + penalty @ beta
        hessian = design.T @ (design * (p * (1 - p))[:, None]) + penalty + np.eye(design.shape[1]) * 1e-9
        step = np.linalg.solve(hessian, gradient)
        beta -= step
        if np.max(np.abs(step)) < cfg["tol"]:
            break
    net = np.array([float(r["net_rupees"]) if r.get("net_rupees") is not None else np.nan for r in rows])
    wins, losses = net[(y == 1) & ~np.isnan(net)], net[(y == 0) & ~np.isnan(net)]
    return SelectionModel(features=list(features), mean=mean, scale=scale, coef=beta[1:], intercept=float(beta[0]),
                          avg_win=float(wins.mean()) if wins.size else 0.0,
                          avg_loss=float(-losses.mean()) if losses.size else 0.0,
                          train_rows=len(rows), train_positive_rate=rate, dropped=dropped)


def score_rows(model: SelectionModel, rows: list[dict], config: dict) -> list[dict]:
    """Probability, EV and the report-only publish flag for each row (no live effect)."""
    if not rows:
        return []
    p = model.probability(rows)
    ev = model.expected_value(p)
    pub = config["publish"]
    out = []
    for row, prob, value in zip(rows, p, ev):
        out.append({**row, "p_t1_before_stop": round(float(prob), 4), "expected_value_rupees": round(float(value), 2),
                    "would_publish": bool(value >= pub["min_expected_value_rupees"] and prob >= pub["min_probability"])})
    return out


# ---- evaluation metrics -------------------------------------------------------------------------------

def brier(p: np.ndarray, y: np.ndarray) -> float | None:
    return float(np.mean((p - y) ** 2)) if len(y) else None


def log_loss(p: np.ndarray, y: np.ndarray) -> float | None:
    if not len(y):
        return None
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def auc(p: np.ndarray, y: np.ndarray) -> float | None:
    """Rank AUC (ties averaged); None when only one class is present."""
    pos, neg = p[y == 1], p[y == 0]
    if not len(pos) or not len(neg):
        return None
    wins = sum(float(np.sum(a > neg)) + 0.5 * float(np.sum(a == neg)) for a in pos)
    return wins / (len(pos) * len(neg))


def reliability(p: np.ndarray, y: np.ndarray, bins: int) -> list[dict]:
    edges = np.linspace(0, 1, bins + 1)
    out = []
    for i in range(bins):
        mask = (p >= edges[i]) & ((p < edges[i + 1]) if i < bins - 1 else (p <= edges[i + 1]))
        if mask.any():
            out.append({"bin": f"{edges[i]:.1f}-{edges[i + 1]:.1f}", "n": int(mask.sum()),
                        "mean_p": round(float(p[mask].mean()), 3), "observed": round(float(y[mask].mean()), 3)})
    return out
