"""Chronological development/holdout split and walk-forward folds (T-052, T-187).

The most recent ``holdout_fraction`` of sessions is the holdout: it is never used for fitting or for the
walk-forward; promotion checks it exactly once. ``holdout_fraction`` lives in ``config/validation.yaml``.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable, Sequence

import yaml

VALIDATION_PATH = Path(__file__).resolve().parents[1] / "config" / "validation.yaml"


def load_validation(path: Path | None = None) -> dict[str, Any]:
    with open(Path(path or VALIDATION_PATH), encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _sorted_unique(sessions: Iterable[Any]) -> list[Any]:
    return sorted(set(sessions))


def chronological_split(sessions: Sequence[Any], holdout_fraction: float | None = None) -> tuple[list, list]:
    """Return ``(development_sessions, holdout_sessions)``, both sorted ascending.

    The most recent ``ceil(n * holdout_fraction)`` sessions are holdout; with >= 2 sessions at least one is
    holdout and at least one stays in development. ``holdout_fraction`` defaults to validation.yaml.
    """
    if holdout_fraction is None:
        holdout_fraction = float(load_validation()["split"]["holdout_fraction"])
    if not 0.0 <= holdout_fraction < 1.0:
        raise ValueError("holdout_fraction must be in [0, 1)")
    ordered = _sorted_unique(sessions)
    n = len(ordered)
    if n < 2:
        return ordered, []
    k = math.ceil(n * holdout_fraction - 1e-9)
    k = min(max(k, 1), n - 1)
    return ordered[: n - k], ordered[n - k:]


def walk_forward(sessions: Sequence[Any], min_train: int, step: int = 1,
                 holdout_fraction: float | None = None, exclude_holdout: bool = True) -> list[tuple[list, list]]:
    """Expanding-window folds ``[(train, test), ...]`` over development sessions only.

    ``sessions`` may be the full list: when ``exclude_holdout`` is true (default) the holdout is removed first
    via :func:`chronological_split`, so no fold ever sees a holdout session. Pass ``exclude_holdout=False``
    only when ``sessions`` already is the development set.
    """
    if min_train < 1 or step < 1:
        raise ValueError("min_train and step must be >= 1")
    dev = chronological_split(sessions, holdout_fraction)[0] if exclude_holdout else _sorted_unique(sessions)
    folds: list[tuple[list, list]] = []
    start = min_train
    while start < len(dev):
        folds.append((dev[:start], dev[start:start + step]))
        start += step
    return folds
