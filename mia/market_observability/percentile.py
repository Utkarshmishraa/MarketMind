"""T-1530: the one latency percentile of the operations views (orchestrator/operations.py, orchestrator/ops_board.py).

Nearest-rank: the smallest recorded value with at least ``p`` of the values at or below it (no interpolation, so the
answer is always a duration that was actually measured). ``p`` is a fraction (0.95 = p95). None when there are no
values. tests/ops/test_t1530_one_set_per_concept.py fails on a second nearest-rank copy."""
from __future__ import annotations

import math
from typing import Iterable


def nearest_rank(values: Iterable[float], p: float) -> float | None:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * p) - 1)] if ordered else None
