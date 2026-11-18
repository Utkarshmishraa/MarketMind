"""Published Drishti credit costs, the table every call is priced from BEFORE it is sent (T-4117).

Sources (retrieved 18 Nov 2026, published, not account-verified; the 19 Nov 2026 discovery run's real debits matched
every price, v2 docs/providers/drishti/capability-coverage-matrix.md):
- D1 https://developers.manasija.in/openapi.json (OpenAPI 3.1.0 "Drishti API" 1.0.0: units, credit_cost per route)
- D2 https://drishti.manasija.in/docs/pricing (per-route credits; earnings and concall detail 3, upcoming free)

Billing rule (D1): a credit is debited only after a successful billable answer; cost = credit_cost x units. A route
that is not listed has no published price and is refused. Detail routes (`/detail`) are priced but never callable:
the matrix measured that they return what the 1-credit list row already has (NEVER_CALL).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

FREE, PAGE, ITEM, REQUEST, READY_ITEM = "free", "page with results", "returned item", "request", "ready item"
MAX_LIMIT = 50   # D1: the largest `limit` of a list route
MAX_SYMBOLS = 20  # D7 https://drishti.manasija.in/docs/guides/pagination-filtering: at most 20 symbols per request


@dataclass(frozen=True)
class Cost:
    """The published price of one route: its unit, standard and detailed rates and the most units one call can bill."""

    unit: str
    standard: float
    detailed: float | None = None   # None: the route has no detailed mode
    max_units: int = 1              # the most units one call can return (per-item routes: the largest limit)
    units_from: str = "limit"       # per-item routes: the parameter that bounds the item count (a number or a list)


COSTS: dict[str, Cost] = {
    "/v1/account": Cost(FREE, 0),
    "/v1/account/limits": Cost(FREE, 0),
    "/v1/account/usage": Cost(FREE, 0),
    "/v1/account/ledger": Cost(FREE, 0),
    "/v1/announcements/categories": Cost(FREE, 0),
    "/v1/earnings/upcoming": Cost(FREE, 0),
    "/v1/concalls/upcoming": Cost(FREE, 0, detailed=5),   # detailed: 5 per page with results
    "/v1/news": Cost(PAGE, 1),
    "/v1/alerts": Cost(PAGE, 5),
    "/v1/block-deals": Cost(ITEM, 1, max_units=MAX_LIMIT),
    "/v1/symbols/metadata": Cost(ITEM, 1, max_units=MAX_SYMBOLS, units_from="symbols"),   # one item per symbol asked
    "/v1/announcements": Cost(ITEM, 1, detailed=2, max_units=MAX_LIMIT),
    "/v1/earnings": Cost(ITEM, 1, detailed=2, max_units=MAX_LIMIT),
    "/v1/concalls": Cost(ITEM, 1, detailed=2, max_units=MAX_LIMIT),
    "/v1/earnings/detail": Cost(REQUEST, 3),
    "/v1/concalls/detail": Cost(REQUEST, 3),
    "/v1/earnings/attachments": Cost(READY_ITEM, 1, max_units=20),
    "/v1/concalls/transcript": Cost(READY_ITEM, 4),
}
# Matrix 19 Nov 2026 section 1: "never use" (3 credits for less than the 1-credit list row).
NEVER_CALL = frozenset({"/v1/earnings/detail", "/v1/concalls/detail"})


class Unpriced(ValueError):
    """The route has no published cost, is never called, or is shaped so its cost cannot be bounded."""


def estimate(route: str, params: dict[str, Any] | None = None) -> float:
    """The most this one call can cost (an upper bound: empty pages and errors cost less)."""
    if route in NEVER_CALL:
        raise Unpriced(f"{route} is a detail route: it returns what the list row already has, so it is never called")
    cost = COSTS.get(route)
    if cost is None:
        raise Unpriced(f"{route} has no published credit cost; it is not callable until a ticket prices it")
    params = params or {}
    detailed = bool(params.get("detailed"))
    if detailed and cost.detailed is None:
        raise Unpriced(f"{route} has no detailed mode")
    rate = cost.detailed if detailed and cost.detailed is not None else cost.standard
    if cost.unit == ITEM:
        bound = params.get(cost.units_from)
        if bound is None:
            raise Unpriced(f"{route} is priced per returned item: send an explicit {cost.units_from}")
        units = len(bound) if isinstance(bound, (list, tuple)) else int(bound)
        if not 1 <= units <= cost.max_units:
            raise Unpriced(f"{route} {cost.units_from} must be 1-{cost.max_units}")
        return rate * units
    if cost.unit == READY_ITEM:
        return rate * cost.max_units
    return rate
