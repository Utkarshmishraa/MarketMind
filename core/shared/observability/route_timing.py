"""T-4131: per-route timings inside one service process, each judged against its budget (the v2 standard,
ADR-0002 section 8), so a slow route shows up on its own console line without searching.

The budget of a route is the ONE budget rule the dev perf capture and the live probe already use
(shared.observability.page_timing.api_budget over core/config/ui/perf-budget.json: the route's ``apiReads`` budgetMs,
else ``apiP95Ms[service]``, else ``defaults.readMs``); nothing here holds a number of its own. The window is the last
KEEP calls per route, in memory only (the durable copy is RequestTelemetry's http_request row in the Operations log).
"""
from __future__ import annotations

import threading
from collections import defaultdict, deque

from shared.observability.page_timing import api_budget, capture_settings
from shared.observability.percentile import nearest_rank

KEEP = 500   # calls kept per route for the percentiles
_lock = threading.Lock()
_calls: dict[tuple[str, str], deque[float]] = defaultdict(lambda: deque(maxlen=KEEP))
_slow: dict[tuple[str, str], int] = defaultdict(int)
_budgets: dict[tuple[str, str], float] = {}


def budget_ms(service: str, route: str) -> float:
    """The budget of ``route`` (a template such as '/api/market/indices') of ``service``, in ms."""
    return api_budget(service, route, capture_settings())


def record(service: str, route: str, ms: float) -> tuple[float, bool]:
    """Store one call's duration; returns (its budget, whether it went over)."""
    key = (service, route)
    budget = budget_ms(service, route)
    over = ms > budget
    with _lock:
        _calls[key].append(ms)
        _budgets[key] = budget
        if over:
            _slow[key] += 1
    return budget, over


def snapshot(service: str | None = None) -> list[dict]:
    """Per route (of ``service``, or all): count, p50, p95, max, budget and how many went over it, slowest p95
    first."""
    with _lock:
        items = [(key, list(calls)) for key, calls in _calls.items() if service is None or key[0] == service]
        rows = [{"service": key[0], "route": key[1], "count": len(calls),
                 "p50_ms": round(nearest_rank(calls, 0.50), 1), "p95_ms": round(nearest_rank(calls, 0.95), 1),
                 "max_ms": round(max(calls), 1), "budget_ms": _budgets.get(key), "over_budget": _slow[key]}
                for key, calls in items if calls]
    return sorted(rows, key=lambda r: r["p95_ms"], reverse=True)


def reset() -> None:
    """Forget every timing (tests)."""
    with _lock:
        _calls.clear()
        _slow.clear()
        _budgets.clear()
