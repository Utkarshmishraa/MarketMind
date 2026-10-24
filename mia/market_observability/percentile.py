"""T-1530: the one latency percentile of the operations views (orchestrator/operations.py, orchestrator/ops_board.py,
orchestrator/budget_report.py, market_observability/page_timing.py).

Nearest-rank: the smallest recorded value with at least ``p`` of the values at or below it (no interpolation, so the
answer is always a duration that was actually measured). ``p`` is a fraction (0.95 = p95). None when there are no
values. ``weights`` (T-1661, one per value): each value stands for that many requests (a sampled row weighs
1 / rate, market_observability.ops_minutes.request_weight); the answer is then the smallest value whose cumulative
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
