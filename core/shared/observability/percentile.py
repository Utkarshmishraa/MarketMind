"""T-1530: the one latency percentile of the operations views (ideas/operations.py, ideas/ops_board.py,
ideas/budget_report.py, shared/observability/page_timing.py).

Nearest-rank: the smallest recorded value with at least ``p`` of the values at or below it (no interpolation, so the
answer is always a duration that was actually measured). ``p`` is a fraction (0.95 = p95). None when there are no
values. ``weights`` (T-1661, one per value): each value stands for that many requests (a sampled row weighs
1 / rate, shared.observability.ops_minutes.request_weight); the answer is then the smallest value whose cumulative
weight reaches ``p`` of the total, the same answer as the unweighted rank when every weight is 1.
tests/ops/test_t1530_one_set_per_concept.py fails on a second nearest-rank copy."""
from __future__ import annotations

import math
from typing import Iterable


def nearest_rank(values: Iterable[float], p: float, weights: Iterable[float] | None = None) -> float | None:
    if weights is None:
        ordered = sorted(values)
        return ordered[max(0, math.ceil(len(ordered) * p) - 1)] if ordered else None
    pairs = sorted((v, w) for v, w in zip(values, weights) if w > 0)
    total = sum(w for _, w in pairs)
    if total <= 0:
        return None
    seen = 0.0
    for value, weight in pairs:
        seen += weight
        if seen >= p * total - 1e-9:
            return value
    return pairs[-1][0]


def percent_rank(values: Iterable[float], value: float) -> float | None:
    """T-2642: the percent (0-100) of ``values`` at or below ``value`` (where one reading stands in its own history:
    India VIX in a year of closes, a 5-minute ATR or Bollinger width in its recent bars). None when there are no
    values. Another concept than nearest_rank (which returns a value for a given percent)."""
    seen = list(values)
    return 100.0 * sum(1 for v in seen if v <= value) / len(seen) if seen else None
