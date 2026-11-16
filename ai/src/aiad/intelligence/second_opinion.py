"""T-3651 (owner 15 Nov 2026): the market-data second opinion on every alert: a small numeric model over the facts known
BEFORE the alert fired (option chain, news labels, the record of similar alerts) -> the chance it reaches its first target
before its stop, beside the base rate. Labelled MODEL, never AI; "small data, measuring" with its n and dates.

Plain Python (no model library: sklearn is not a dependency of either side, numpy is not in ai/'s runtime): an L2 logistic
regression fitted by Newton steps on standardised features, a missing value is the training mean plus a per-source UNKNOWN
flag (never 0), Platt calibration on walk-forward out-of-sample scores (each fold calibrated on EARLIER folds only:
review C F-4, 17 Nov 2026). Development span only: the newest
``HOLDOUT_FRACTION`` of sessions (core config/validation.yaml split.holdout_fraction, T-052) is never fitted, calibrated or
measured; its n and dates are reported so the later check can use it once.

The host (core ideas, ideas/alerts/second_opinion.py) sends the facts and keeps the fact log; this module owns the model,
its versioned artifact and its scores. Nothing here reaches a gate, an approval, a size or an order: the badge it feeds
never blocks, delays or silences an alert.

Measured skill (review C F-4 / F-6, 17 Nov 2026): ``beats_base`` is True only when the walk-forward scores (calibrated on
earlier sessions only) were measured over at least ``MIN_SKILL_SESSIONS`` sessions AND the session-clustered bootstrap
lower bound of (base-rate Brier - model Brier) is above zero (``skill_of``). Fewer sessions: NOT_ENOUGH_DATA, and the
host keeps the agree / disagree chip, its sort tilt and any WORKS / FAILS word off. A model written before this rule (no
``skill`` block) never counts as skilled (``skilled``).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = "second_opinion.model/1"
FACTS_SCHEMA = "second_opinion.facts/1"
LABEL = "MODEL"
SMALL_DATA = "small data, measuring"
UNKNOWN = "UNKNOWN"
SHIPPED_PATH = Path(__file__).with_name("second_opinion_model.json")
STATE_DIR_NAME = "second_opinion"
HOLDOUT_FRACTION = 0.25     # core config/validation.yaml split.holdout_fraction (T-052): the newest quarter is never touched
MIN_TRAIN_SESSIONS = 10     # core config/validation.yaml split.walk_forward_min_train
L2 = 1.0                    # ridge on standardised features. UNCALIBRATED (small data: a strong pull to the base rate)
NEWTON_STEPS = 25
MIN_ROWS = 40               # fewer labelled development rows: no model (the badge says measuring)
MIN_CALIBRATION_ROWS = 30   # fewer out-of-sample rows: no Platt step (identity)
MAX_FEATURE_MISSING = 0.95  # a feature missing in more of the training rows is dropped (its UNKNOWN flag stays)
# review C F-4: the fewest out-of-sample sessions a "beats the base rate" claim needs (the reviewer's suggestion), the
# bootstrap's replicates, lower quantile and seed. UNCALIBRATED conventions.
MIN_SKILL_SESSIONS = 30
SKILL_REPS = 1000
SKILL_LOWER = 0.05
SKILL_SEED = 20261117
NOT_ENOUGH, BEATS, NO_SKILL = "NOT_ENOUGH_DATA", "BEATS_BASE_RATE", "DOES_NOT_BEAT_BASE_RATE"

CHAIN_FIELDS = ("pcr_tilt", "pcr_change_tilt", "oi_tilt", "atm_iv", "atm_iv_change", "max_pain_tilt")
FEATURES = (*(f"market_{f}" for f in CHAIN_FIELDS), *(f"own_{f}" for f in CHAIN_FIELDS),
            "news_supporting", "news_conflicting", "news_related", "similar_win", "is_index", "side_call",
            "market_unknown", "own_unknown", "news_unknown", "similar_unknown")


# ── the facts -> one feature row (UNKNOWN stays missing; a flag says which source was unknown) ──

def _num(value: Any) -> float | None:
    if value is None or isinstance(value, (str, bool)):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _known(block: Any) -> dict | None:
    return block if isinstance(block, Mapping) and block.get("status") == "OK" else None


def _tilt(value: float | None, direction: int | None) -> float | None:
    return None if value is None or direction is None else value * direction


def _chain(block: Mapping | None, direction: int | None) -> dict[str, float | None]:
    if block is None:
        return dict.fromkeys(CHAIN_FIELDS)
    pcr, ce, pe = _num(block.get("pcr")), _num(block.get("ce_oi_change_pct")), _num(block.get("pe_oi_change_pct"))
    return {"pcr_tilt": _tilt(None if pcr is None else pcr - 1.0, direction),
            "pcr_change_tilt": _tilt(_num(block.get("pcr_change")), direction),
            "oi_tilt": _tilt(None if ce is None or pe is None else pe - ce, direction),
            "atm_iv": _num(block.get("atm_iv")), "atm_iv_change": _num(block.get("atm_iv_change")),
            "max_pain_tilt": _tilt(_num(block.get("max_pain_distance_pct")), direction)}


def features(facts: Mapping) -> dict[str, float | None]:
    """One row of model inputs from the host's facts (``FACTS_SCHEMA``). A source recorded as UNKNOWN gives missing values
    and its ``*_unknown`` flag 1: an unknown is never read as 0."""
    direction = facts.get("direction") if facts.get("direction") in (1, -1) else None
    market, own = _known(facts.get("market_chain")), _known(facts.get("own_chain"))
    news, similar = _known(facts.get("news")), _known(facts.get("similar"))
    out: dict[str, float | None] = {}
    out.update({f"market_{k}": v for k, v in _chain(market, direction).items()})
    out.update({f"own_{k}": v for k, v in _chain(own, direction).items()})
    labels = set(news.get("labels") or []) if news else set()
    for name, code in (("news_supporting", "SUPPORTING_CATALYST"), ("news_conflicting", "CONFLICTING_CATALYST"),
                       ("news_related", "RELATED_NEWS")):
        out[name] = (1.0 if code in labels else 0.0) if news else None
    win = _num(similar.get("win_pct")) if similar else None
    out["similar_win"] = None if win is None else win / 100.0
    out["is_index"] = 1.0 if facts.get("is_index") is True else 0.0 if facts.get("is_index") is False else None
    side = facts.get("side")
    out["side_call"] = 1.0 if side == "CE" else 0.0 if side == "PE" else None
    out["market_unknown"], out["own_unknown"] = float(market is None), float(own is None)
    out["news_unknown"], out["similar_unknown"] = float(news is None), float(similar is None)
    return out


# ── small linear algebra (a few dozen features at most) ──

def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting; ``a`` is positive definite here (the L2 term), so it never fails."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        p = m[col][col] or 1e-12
        for r in range(col + 1, n):
            f = m[r][col] / p
            if f:
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / (m[r][r] or 1e-12)
    return x


def _sigmoid(z: float) -> float:
    z = max(-30.0, min(30.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def _logistic(x: list[list[float]], y: list[int], l2: float, penalise_first: bool = False) -> list[float]:
    """Weights (column 0 = intercept) of an L2 logistic regression by Newton steps; the intercept is not penalised."""
    k = len(x[0])
    w = [0.0] * k
    for _ in range(NEWTON_STEPS):
        grad = [0.0] * k
        hess = [[0.0] * k for _ in range(k)]
        for row, target in zip(x, y):
            p = _sigmoid(sum(a * b for a, b in zip(w, row)))
            g, h = p - target, max(p * (1 - p), 1e-9)
            for i in range(k):
                grad[i] += g * row[i]
                hi = h * row[i]
                if hi:
                    for j in range(i, k):
                        hess[i][j] += hi * row[j]
        for i in range(k):
            for j in range(i):
                hess[i][j] = hess[j][i]
            if i or penalise_first:
                grad[i] += l2 * w[i]
                hess[i][i] += l2
        step = _solve(hess, grad)
        w = [a - b for a, b in zip(w, step)]
        if max(abs(s) for s in step) < 1e-7:
            break
    return w


# ── fit / score ──

def _columns(rows: list[dict[str, float | None]]) -> tuple[list[str], dict[str, float], dict[str, float], list[str]]:
    keep, mean, scale, dropped = [], {}, {}, []
    for name in FEATURES:
        values = [r[name] for r in rows if r.get(name) is not None]
        if len(values) < max(2, (1 - MAX_FEATURE_MISSING) * len(rows)):
            dropped.append(name)
            continue
        mu = sum(values) / len(values)
        sd = math.sqrt(sum((v - mu) ** 2 for v in values) / len(values))
        if sd < 1e-12:
            dropped.append(name)
            continue
        keep.append(name)
        mean[name], scale[name] = mu, sd
    return keep, mean, scale, dropped


def _design(rows: list[dict[str, float | None]], keep: list[str], mean: dict, scale: dict) -> list[list[float]]:
    return [[1.0, *(0.0 if r.get(n) is None else (r[n] - mean[n]) / scale[n] for n in keep)] for r in rows]


def fit_core(rows: list[dict[str, float | None]], labels: list[int]) -> dict:
    """The fitted logistic part: kept features, their training mean and scale, weights."""
    keep, mean, scale, dropped = _columns(rows)
    w = _logistic(_design(rows, keep, mean, scale), labels, L2) if rows else [0.0]
    return {"features": keep, "dropped": dropped, "mean": mean, "scale": scale, "intercept": w[0],
            "coef": dict(zip(keep, w[1:]))}


def logit(core: Mapping, row: Mapping[str, float | None]) -> float:
    z = float(core["intercept"])
    for name in core["features"]:
        v = row.get(name)
        if v is not None:
            z += float(core["coef"][name]) * (float(v) - float(core["mean"][name])) / float(core["scale"][name])
    return z


def _platt(scores: list[float], labels: list[int]) -> tuple[float, float]:
    """(a, b): p = sigmoid(a + b * logit). Identity when there are too few rows or the slope is not positive."""
    if len(scores) < MIN_CALIBRATION_ROWS or len(set(labels)) < 2:
        return 0.0, 1.0
    a, b = _logistic([[1.0, s] for s in scores], labels, 1e-3, penalise_first=False)
    return (a, b) if b > 0 else (0.0, 1.0)


def _brier(ps: list[float], ys: list[int]) -> float | None:
    return round(sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ys), 4) if ys else None


def _accuracy(ps: list[float], ys: list[int]) -> float | None:
    return round(sum(int((p >= 0.5) == bool(y)) for p, y in zip(ps, ys)) / len(ys), 4) if ys else None


def _gain_bound(p_model: list[float], p_ref: list[float], ys: list[int], sessions: list[str]) -> tuple[int, float, float]:
    """(sessions, Brier gain of the model over the reference, its seeded session-clustered bootstrap lower bound)."""
    import random
    per: dict[str, list[float]] = {}
    for pm, pr, y, s in zip(p_model, p_ref, ys, sessions):
        d = per.setdefault(s, [0.0, 0.0])
        d[0] += (pr - y) ** 2 - (pm - y) ** 2
        d[1] += 1
    cells, k = list(per.values()), len(per)
    if not k:
        return 0, 0.0, 0.0
    gain = sum(c[0] for c in cells) / sum(c[1] for c in cells)
    rng = random.Random(SKILL_SEED)
    boot = []
    for _ in range(SKILL_REPS):
        pick = [cells[rng.randrange(k)] for _ in range(k)]
        boot.append(sum(c[0] for c in pick) / sum(c[1] for c in pick))
    boot.sort()
    return k, gain, boot[int(SKILL_LOWER * len(boot))]


def simple_reader(facts: Mapping, base: float) -> float:
    """Workstream C (17 Nov 2026): the simple baseline the model must also beat: the similar-alert win share known before
    the alert (the facts' ``similar`` block), else the base rate. On the 16 Nov walk-forward (12 sessions, 1,038 alerts)
    it scored Brier 0.2140 against the model's 0.2213 and the base rate's 0.2334."""
    win = features(facts).get("similar_win")
    return base if win is None else min(0.99, max(0.01, float(win)))


def skill_of(p_model: list[float], p_base: list[float], ys: list[int], sessions: list[str],
             min_sessions: int = MIN_SKILL_SESSIONS, p_simple: list[float] | None = None) -> dict:
    """Review C F-4: does the model's walk-forward Brier beat the base rate's on the same rows? {state, sessions,
    gain, lower, words}: NOT_ENOUGH_DATA under ``min_sessions`` out-of-sample sessions; else a session-clustered
    bootstrap (whole sessions resampled, seeded) of the Brier gain (base - model): BEATS_BASE_RATE only when its
    ``SKILL_LOWER`` quantile is above zero. Workstream C (17 Nov 2026): with ``p_simple`` (``simple_reader`` on the same
    rows) the model must ALSO beat that simple baseline the same way (``vs_simple``), or it is DOES_NOT_BEAT."""
    k, gain, lower = _gain_bound(p_model, p_base, ys, sessions)
    if k < min_sessions:
        return {"state": NOT_ENOUGH, "sessions": k, "gain": None, "lower": None,
                "words": f"not enough data: {k} sessions measured out of sample (at least {min_sessions} needed)"}
    state = BEATS if lower > 0 else NO_SKILL
    words = (f"beats the base rate: Brier gain {gain:.4f}, lower bound {lower:.4f} over {k} sessions" if state == BEATS
             else f"does not beat the base rate: Brier gain {gain:.4f}, lower bound {lower:.4f} over {k} sessions")
    out: dict[str, Any] = {"state": state, "sessions": k, "gain": round(gain, 6), "lower": round(lower, 6), "words": words}
    if p_simple is not None:
        _, g2, l2 = _gain_bound(p_model, p_simple, ys, sessions)
        out["vs_simple"] = {"gain": round(g2, 6), "lower": round(l2, 6), "reader": "similar-alert win share"}
        if state == BEATS and l2 <= 0:
            out["state"] = NO_SKILL
            out["words"] = (f"does not beat the similar-alert win share: Brier gain {g2:.4f}, lower bound {l2:.4f} over "
                            f"{k} sessions (it beats the base rate by {gain:.4f})")
    return out


def skilled(model: Mapping | None) -> bool:
    """The one 'has measured skill' reading of a model artifact: a ``skill`` block that says BEATS_BASE_RATE (a model
    written before review C F-4 has none and never counts)."""
    return bool(model) and bool(model.get("beats_base")) and (model.get("skill") or {}).get("state") == BEATS


def known_before(rows: list[Mapping]) -> tuple[list[Mapping], int]:
    """Workstream A7 (17 Nov 2026): (the examples whose facts were all known at their alert's time, how many were
    refused). An example with no alert time, an outcome field or any value dated after its alert is never trained on
    (alert_explainer.check_known_before, the one look-ahead check of ai)."""
    from aiad.intelligence.alert_explainer import FutureData, check_known_before
    kept, late = [], 0
    for e in rows:
        try:
            at = datetime.fromisoformat(str(e.get("at") or e["facts"].get("at")))
            if at.tzinfo is None:
                raise FutureData("the alert time has no time zone")
            check_known_before({k: v for k, v in e["facts"].items() if k not in ("at", "session")}, at)
        except (FutureData, ValueError, TypeError):
            late += 1
            continue
        kept.append(e)
    return kept, late


def split_sessions(sessions: Iterable[str], holdout_fraction: float = HOLDOUT_FRACTION) -> tuple[list[str], list[str]]:
    """(development, holdout): the newest ``holdout_fraction`` of sessions is the holdout (at least one when any)."""
    ordered = sorted(set(sessions))
    cut = len(ordered) - max(1 if ordered else 0, int(math.ceil(len(ordered) * holdout_fraction)))
    return ordered[:max(cut, 0)], ordered[max(cut, 0):]


def train(examples: list[Mapping], *, trained_at: datetime | None = None,
          holdout_fraction: float = HOLDOUT_FRACTION, min_train_sessions: int = MIN_TRAIN_SESSIONS) -> dict:
    """The model artifact from labelled examples [{session, facts, label (0/1)}]. Development span only; measured
    walk-forward (expanding window, one session per fold), Platt-calibrated on those out-of-sample scores (each fold's
    calibration fitted on the EARLIER folds only: review C F-4), compared with the base rate of each fold's training
    window; ``beats_base`` from ``skill_of``."""
    trained_at = trained_at or datetime.now(UTC)
    rows = [e for e in examples if e.get("label") in (0, 1) and e.get("session") and isinstance(e.get("facts"), Mapping)]
    rows, late = known_before(rows)
    dev, hold = split_sessions((e["session"] for e in rows), holdout_fraction)
    dev_set = set(dev)
    dev_rows = sorted((e for e in rows if e["session"] in dev_set), key=lambda e: (e["session"], str(e.get("at") or "")))
    feats = [features(e["facts"]) for e in dev_rows]
    ys = [int(e["label"]) for e in dev_rows]
    held = [e for e in rows if e["session"] not in dev_set]
    out: dict[str, Any] = {
        "schema": SCHEMA, "label": LABEL, "words": SMALL_DATA, "trained_at": trained_at.isoformat(),
        "target": "first target before the stop", "facts_schema": FACTS_SCHEMA,
        "n": len(dev_rows), "span": {"first": dev[0] if dev else None, "last": dev[-1] if dev else None, "sessions": len(dev)},
        "holdout": {"n": len(held), "first": hold[0] if hold else None, "last": hold[-1] if hold else None,
                    "sessions": len(hold), "note": "never fitted, calibrated or measured"},
        "base_rate": round(sum(ys) / len(ys), 4) if ys else None, "l2": L2,
        "refused_future_facts": late,
    }
    if len(dev_rows) < MIN_ROWS or len(set(ys)) < 2:
        out.update(ready=False, reason=f"too few labelled development alerts ({len(dev_rows)}; at least {MIN_ROWS})")
        out["version"] = _version(out)
        return out
    # walk-forward: fit on the sessions before, score the next one
    folds: list[tuple[str, list[float], list[int], float]] = []
    for i in range(min(min_train_sessions, len(dev) - 1), len(dev)):
        before, now = set(dev[:i]), dev[i]
        tr = [k for k, e in enumerate(dev_rows) if e["session"] in before]
        te = [k for k, e in enumerate(dev_rows) if e["session"] == now]
        if not tr or not te or len({ys[k] for k in tr}) < 2:
            continue
        core = fit_core([feats[k] for k in tr], [ys[k] for k in tr])
        base = sum(ys[k] for k in tr) / len(tr)
        folds.append((now, [logit(core, feats[k]) for k in te], [ys[k] for k in te], base,
                      [simple_reader(dev_rows[k]["facts"], base) for k in te]))
    p_raw, p_cal, p_base, y_oos, s_oos, p_simple = [], [], [], [], [], []
    for j, (session, scores, labels, base, simple) in enumerate(folds):
        earlier_s = [x for f in folds[:j] for x in f[1]]    # never a later session (review C F-4)
        earlier_y = [y for f in folds[:j] for y in f[2]]
        a, b = _platt(earlier_s, earlier_y)
        p_raw += [_sigmoid(s) for s in scores]
        p_cal += [_sigmoid(a + b * s) for s in scores]
        p_base += [base] * len(labels)
        p_simple += simple
        y_oos += labels
        s_oos += [session] * len(labels)
    core = fit_core(feats, ys)
    a, b = _platt([s for f in folds for s in f[1]], y_oos)
    brier_model, brier_base = _brier(p_cal, y_oos), _brier(p_base, y_oos)
    metrics = {"n_out_of_sample": len(y_oos), "folds": len(folds),
               "fold_sessions": [f[0] for f in folds], "base_rate_out_of_sample": round(sum(y_oos) / len(y_oos), 4) if y_oos else None,
               "brier_model": brier_model, "brier_model_uncalibrated": _brier(p_raw, y_oos), "brier_base_rate": brier_base,
               "brier_simple_reader": _brier(p_simple, y_oos),
               "accuracy_model": _accuracy(p_cal, y_oos), "accuracy_base_rate": _accuracy(p_base, y_oos),
               "basis": "walk-forward over development sessions (expanding window, one session per fold); "
                        "calibration of each fold fitted on the earlier folds only; base rate = the fold's "
                        "training-window share; skill = session-clustered bootstrap of the Brier gain"}
    skill = skill_of(p_cal, p_base, y_oos, s_oos, p_simple=p_simple)
    out.update(ready=True, beats_base=skill["state"] == BEATS, skill=skill, metrics=metrics,
               platt=[round(a, 6), round(b, 6)],
               features=core["features"], dropped=core["dropped"],
               mean={k: round(v, 8) for k, v in core["mean"].items()},
               scale={k: round(v, 8) for k, v in core["scale"].items()},
               coef={k: round(v, 8) for k, v in core["coef"].items()}, intercept=round(core["intercept"], 8))
    out["version"] = _version(out)
    return out


def _version(model: Mapping) -> str:
    body = json.dumps({k: v for k, v in model.items() if k not in ("version", "trained_at")}, sort_keys=True, default=str)
    stamp = str(model.get("trained_at") or "")[:10].replace("-", "")
    return f"so-{stamp}-{hashlib.sha256(body.encode()).hexdigest()[:8]}"


def score(facts: Mapping, model: Mapping | None) -> dict:
    """{label, words, version, n, span, base_rate, beats_base, probability | None, reason}: the model's read of one alert.
    No model, a model not ready or facts of another schema: no probability (the badge says measuring)."""
    head = {"label": LABEL, "words": SMALL_DATA}
    if not model:
        return {**head, "probability": None, "reason": "no model yet"}
    head.update(version=model.get("version"), n=model.get("n"), span=model.get("span"), base_rate=model.get("base_rate"),
                beats_base=skilled(model), skill_state=(model.get("skill") or {}).get("state") or NOT_ENOUGH,
                skill=(model.get("skill") or {}).get("words") or "not measured under the walk-forward skill rule")
    if not model.get("ready"):
        return {**head, "probability": None, "reason": str(model.get("reason") or "model not ready")}
    if facts.get("schema") != FACTS_SCHEMA:
        return {**head, "probability": None, "reason": "facts of another schema"}
    a, b = model.get("platt") or (0.0, 1.0)
    p = _sigmoid(float(a) + float(b) * logit(model, features(facts)))
    return {**head, "probability": round(p, 4), "reason": None}


# ── the versioned artifact: the state folder's newest valid model, else the one shipped with the code ──

def state_dir(data_dir: Path | None = None) -> Path:
    if data_dir is None:
        from aiad.storage.db import default_data_dir
        data_dir = default_data_dir()
    return Path(data_dir) / STATE_DIR_NAME


def save(model: Mapping, folder: Path) -> Path:
    """Write ``<version>.json`` (never overwritten: a version is content-addressed) and point ``active.json`` at it."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{model['version']}.json"
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(model, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    pointer = folder / "active.json.tmp"
    pointer.write_text(json.dumps({"version": model["version"], "file": path.name}), encoding="utf-8")
    os.replace(pointer, folder / "active.json")
    return path


def _read(path: Path) -> dict | None:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) and body.get("schema") == SCHEMA and body.get("version") else None


_cache: dict[str, Any] = {}


def load(folder: Path | None = None, shipped: Path = SHIPPED_PATH) -> dict | None:
    """The active model: the state folder's ``active.json`` target when readable, else the shipped artifact. Cached by
    file time, so a retrain is picked up without a restart."""
    candidates: list[Path] = []
    if folder is not None:
        try:
            pointer = json.loads((folder / "active.json").read_text(encoding="utf-8"))
            candidates.append(folder / str(pointer.get("file")))
        except (OSError, ValueError, AttributeError):
            pass
    candidates.append(shipped)
    for path in candidates:
        try:
            stamp = (str(path), path.stat().st_mtime)
        except OSError:
            continue
        if _cache.get("stamp") == stamp:
            return _cache["model"]
        model = _read(path)
        if model is not None:
            _cache.update(stamp=stamp, model=model)
            return model
    return None


def summary(model: Mapping | None) -> dict:
    """What the model is, for the host and the AI page: label, n, dates, base rate, the measured record."""
    if not model:
        return {"label": LABEL, "words": SMALL_DATA, "ready": False, "reason": "no model yet"}
    keep = ("schema", "version", "label", "words", "trained_at", "target", "n", "span", "holdout", "base_rate", "ready",
            "beats_base", "metrics", "reason", "features", "dropped")
    return {k: model[k] for k in keep if k in model}


# ── the news part of the backfill: what the news store knew before each alert (aiad.news.context, known before T) ──

def news_fact(body: Mapping | None) -> dict:
    """The facts' ``news`` block from a context read; no run before T or a stale store: UNKNOWN (nothing known is not
    "no news")."""
    if not body or body.get("store_status") != "OK" or body.get("label") in ("NEWS_UNAVAILABLE", "NEWS_STALE"):
        status = str((body or {}).get("store_status") or "unavailable").lower()
        return {"status": UNKNOWN, "reason": f"news store {status} at the alert time"}
    return {"status": "OK", "label": body.get("label"), "labels": list(body.get("labels") or []),
            "store_status": body.get("store_status")}


def news_backfill(conn: Any, alerts: list[Mapping]) -> list[dict]:
    """{key, news} for each alert {key, at, symbol, direction}, from a read-only copy of the news store."""
    from aiad.news import context
    out = []
    for a in alerts:
        side = {1: "BULLISH", -1: "BEARISH"}.get(a.get("direction"))
        try:
            fact = news_fact(context.read(conn, datetime.fromisoformat(a["at"]), str(a.get("symbol") or ""), side))
        except Exception as exc:  # noqa: BLE001 - one unreadable read is that alert's UNKNOWN, never a 0
            # a store copy from before the news history (T-3609, 14 Nov 2026) holds no known-before-T versions: labels
            # worked out today for older reports were not known then, so nothing is reconstructed
            missing = "no such table: news_observations" in str(exc)
            fact = {"status": UNKNOWN, "reason": "no known-before-T news history for this time" if missing
                    else f"news read failed: {type(exc).__name__}"}
        out.append({"key": a["key"], "news": fact})
    return out


# ── CLI: python -m aiad.intelligence.second_opinion train --rows examples.jsonl --out model.json ──

def _main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="T-3651 second opinion model")
    sub = parser.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train", help="fit on labelled examples (JSON lines: session, at, facts, label)")
    t.add_argument("--rows", required=True)
    t.add_argument("--out", required=True)
    nb = sub.add_parser("news", help="news labels known before each alert, from a COPY of the news store")
    nb.add_argument("--news-db", required=True)
    nb.add_argument("--alerts", required=True)
    nb.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.cmd == "news":
        import sqlite3
        conn = sqlite3.connect(f"file:{Path(args.news_db).as_posix()}?mode=ro&immutable=1", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            alerts = [json.loads(x) for x in Path(args.alerts).read_text(encoding="utf-8").splitlines() if x.strip()]
            rows = news_backfill(conn, alerts)
        finally:
            conn.close()
        Path(args.out).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
        print(f"news facts: {len(rows)} alerts, known for {sum(r['news']['status'] == 'OK' for r in rows)}", flush=True)
        return 0
    examples = [json.loads(line) for line in Path(args.rows).read_text(encoding="utf-8").splitlines() if line.strip()]
    model = train(examples)
    Path(args.out).write_text(json.dumps(model, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary(model), indent=1), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
