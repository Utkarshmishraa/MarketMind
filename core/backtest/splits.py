"""Chronological development/holdout split and walk-forward folds (T-052, T-187).

The most recent ``holdout_fraction`` of sessions is the holdout: it is never used for fitting or for the
walk-forward; promotion checks it exactly once. ``holdout_fraction`` lives in ``config/validation.yaml``.

``split.calibration_sessions`` (T-219, F9-3) lists sessions already used for calibration, tuning or benchmarking.
They are never holdout. :func:`embargoed_split` (the backtest, certification and every scored split) drops them from
both sets (T-2349, owner 30 Oct 2026); the older :func:`chronological_split` of the research tools moves a looked-at
holdout candidate to development instead. Walk-forward folds run in calendar order over development.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable, Sequence


VALIDATION_PATH = Path(__file__).resolve().parents[1] / "config" / "validation.yaml"
SPLIT_RULE = "chronological_embargo_drop_calibration_v2"   # T-2349: calibration dropped from both sets


def load_validation(path: Path | None = None) -> dict[str, Any]:
    """config/validation.yaml, read every call and parsed once per file content (config_cache, an own copy per caller;
    T-1515 / T-2790: the evidence fingerprint reads it once per list read)."""
    from config_cache import parse_yaml
    source = Path(path or VALIDATION_PATH)
    return parse_yaml(source.read_bytes(), str(source)) or {}


def _sorted_unique(sessions: Iterable[Any]) -> list[Any]:
    return sorted(set(sessions))


def _iso(session: Any) -> str:
    return session.isoformat() if hasattr(session, "isoformat") else str(session)[:10]


def calibration_sessions(validation: dict | None = None) -> list[str]:
    """Sessions already used for calibration/tuning/benchmarking (``split.calibration_sessions``), ISO dates."""
    split = (validation if validation is not None else load_validation()).get("split") or {}
    return sorted(_iso(s) for s in split.get("calibration_sessions") or [])


def chronological_split(sessions: Sequence[Any], holdout_fraction: float | None = None,
                        calibration: Iterable[Any] | None = None) -> tuple[list, list]:
    """Return ``(development_sessions, holdout_sessions)``, both sorted ascending.

    The most recent ``ceil(n * holdout_fraction)`` sessions are holdout candidates; with >= 2 sessions at least
    one is a candidate and at least one stays in development. Candidates listed in ``calibration`` (default
    ``split.calibration_sessions``) move to development, so the holdout never contains a session that was
    looked at — and may be empty. Defaults come from validation.yaml.
    """
    validation = None
    if holdout_fraction is None or calibration is None:
        validation = load_validation()
    if holdout_fraction is None:
        holdout_fraction = float(validation["split"]["holdout_fraction"])
    if not 0.0 <= holdout_fraction < 1.0:
        raise ValueError("holdout_fraction must be in [0, 1)")
    seen = {_iso(s) for s in calibration} if calibration is not None else set(calibration_sessions(validation))
    ordered = _sorted_unique(sessions)
    n = len(ordered)
    if n < 2:
        return ordered, []
    k = math.ceil(n * holdout_fraction - 1e-9)
    k = min(max(k, 1), n - 1)
    dev, hold = ordered[: n - k], ordered[n - k:]
    if seen:
        dev += [s for s in hold if _iso(s) in seen]
        hold = [s for s in hold if _iso(s) not in seen]
    return dev, hold


def embargo_sessions(validation: dict | None = None) -> int:
    """Configured gap between a training window and any later evaluation window.

    An explicit ``split.embargo_sessions`` wins. Otherwise use the full label horizon
    (which counts the entry session as one) as a conservative buffer.
    """
    v = validation if validation is not None else load_validation()
    value = (v.get("split") or {}).get("embargo_sessions")
    if value is None:
        value = (v.get("labelling") or {}).get("horizon_sessions", 0)
    return max(0, int(value or 0))


def embargoed_split(sessions: Sequence[Any], holdout_fraction: float | None = None,
                    calibration: Iterable[Any] | None = None, embargo: int | None = None) -> dict[str, Any]:
    """Split into chronological development, embargo and holdout sets (T-2349, research rule S2).

    The calibration sessions (``split.calibration_sessions``, already looked at) are dropped from BOTH sets: they are
    neither development nor holdout. Of the remaining sessions the most recent ``ceil(n * holdout_fraction)`` are the
    holdout and the ``embargo`` sessions immediately before it belong to neither set. Owner decision 30 Oct 2026
    (option A, docs/DECISIONS.md): the old rule (holdout strictly after the last calibration session) left 12-15
    sessions, so no cell could reach the 40 holdout sessions certification asks for.
    """
    validation = None
    if holdout_fraction is None or calibration is None or embargo is None:
        validation = load_validation()
    if holdout_fraction is None:
        holdout_fraction = float(validation["split"]["holdout_fraction"])
    if not 0.0 <= holdout_fraction < 1.0:
        raise ValueError("holdout_fraction must be in [0, 1)")
    if embargo is None:
        embargo = embargo_sessions(validation)
    embargo = max(0, int(embargo))
    seen = sorted(_iso(s) for s in (calibration if calibration is not None else calibration_sessions(validation)))
    dropped = set(seen)
    ordered = [s for s in _sorted_unique(sessions) if _iso(s) not in dropped]
    n = len(ordered)
    result: dict[str, Any] = {"rule": SPLIT_RULE, "development": [], "embargo": [], "holdout": [],
                              "calibration_sessions": seen, "embargo_sessions": embargo,
                              "holdout_fraction": holdout_fraction}
    if n < 2:
        result["development"] = ordered
        return result
    k = min(max(math.ceil(n * holdout_fraction - 1e-9), 1), n - 1)
    first_holdout = n - k
    gap_start = max(0, first_holdout - embargo)
    result["development"] = ordered[:gap_start]
    result["embargo"] = ordered[gap_start:first_holdout]
    result["holdout"] = ordered[first_holdout:]
    return result


FIXED_WINDOW_RULE = "fixed_dated_holdout_window_v1"   # T-3496


def lane_holdout_window(validation: dict | None = None) -> tuple[str, str]:
    """T-3496: the options lane tuning's fixed holdout window (``lane_tuning.holdout_from`` / ``holdout_to``, ISO dates).
    A missing or reversed window raises: the tuning never falls back to a rolling holdout."""
    block = (validation if validation is not None else load_validation()).get("lane_tuning") or {}
    start, end = str(block.get("holdout_from") or "")[:10], str(block.get("holdout_to") or "")[:10]
    if len(start) != 10 or len(end) != 10 or start > end:
        raise ValueError(f"validation.yaml lane_tuning holdout window is missing or reversed: {start!r} to {end!r}")
    return start, end


def fixed_window_split(sessions: Sequence[Any], start: str, end: str) -> dict[str, Any]:
    """T-3496: a FIXED dated holdout window that never rolls. Sessions inside [start, end] are the holdout and are never
    development, whatever night it is; every other session is development (the days after the window included, so the
    loop keeps learning without touching the window). ``complete``: a session after ``end`` is held, so every recorded
    day of the window is in (the holdout is read only then)."""
    ordered = [_iso(s) for s in _sorted_unique(sessions)]
    hold = [s for s in ordered if start <= s <= end]
    return {"rule": FIXED_WINDOW_RULE, "window": [start, end], "holdout": hold,
            "development": [s for s in ordered if not start <= s <= end],
            "complete": bool(ordered) and ordered[-1] > end}


def horizon_embargo(rows: Iterable[dict], validation: dict | None = None) -> int:
    """T-1581: the gap a set of labelled trades needs: at least the configured gap (:func:`embargo_sessions`) and at
    least the longest labelling horizon among ``rows`` (``horizon_sessions``, entry session = 1). A positional stock
    idea held 10 sessions must not be scored in development on bars that are holdout (Lopez de Prado 2018, ch. 7)."""
    base = embargo_sessions(validation)
    return max([base] + [int(r.get("horizon_sessions") or 0) for r in rows])


def widen_embargo(split_result: dict[str, Any], embargo: int) -> dict[str, Any]:
    """T-1581: the global calendar split (one for every layer, F9-3) with a gap of at least ``embargo`` sessions before
    the holdout. Development never changes, so no layer's development becomes another layer's holdout; the first
    holdout sessions move into the gap instead (they stay unscored). A split whose gap is already that long is
    returned unchanged."""
    embargo = max(0, int(embargo))
    gap, hold = list(split_result.get("embargo") or []), list(split_result.get("holdout") or [])
    if embargo <= int(split_result.get("embargo_sessions") or 0) or not hold:
        return split_result
    move = max(0, embargo - len(gap))
    return {**split_result, "embargo": gap + hold[:move], "holdout": hold[move:], "embargo_sessions": embargo}


def walk_forward(sessions: Sequence[Any], min_train: int, step: int = 1,
                 holdout_fraction: float | None = None, exclude_holdout: bool = True,
                 calibration: Iterable[Any] | None = None, embargo: int | None = None) -> list[tuple[list, list]]:
    """Expanding-window folds with a purged gap: ``[(train, test), ...]``.

    ``sessions`` may be the full list: when ``exclude_holdout`` is true (default),
    :func:`embargoed_split` removes both the holdout and the gap before it. Each fold
    then skips ``embargo`` sessions between its last train and first test session. The
    default gap is the configured split gap, or the full label horizon when unset.
    Pass ``exclude_holdout=False`` only when ``sessions`` already is the development set.
    """
    if min_train < 1 or step < 1:
        raise ValueError("min_train and step must be >= 1")
    dev = (embargoed_split(sessions, holdout_fraction, calibration, embargo)["development"] if exclude_holdout
           else _sorted_unique(sessions))
    gap = embargo_sessions() if embargo is None else max(0, int(embargo))
    folds: list[tuple[list, list]] = []
    start = min_train
    while start + gap < len(dev):
        test_start = start + gap
        folds.append((dev[:start], dev[test_start:test_start + step]))
        start += step
    return folds
