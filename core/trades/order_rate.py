"""Stage 0 of D-015 (owner 21 Nov 2026: approved, stage 0 only): the order-rate planner and the broker-reply states.

PURE: no clock, no I/O, no transport. The dry-run recorder (trades/dry_run_orders.py ``Guard``) asks it whether one more order
at a time would break a rate rule, and what a broker answer means. Nothing here sends anything.

Kite Connect v3 "Exceptions and errors" (https://kite.trade/docs/connect/v3/exceptions/, read 21 Nov 2026): 10 orders a
second, 400 a minute, 5000 a day per API key across all segments, 25 modifications per order (after which the order must be
cancelled and re-placed), 429 "too many requests". MarketMind's own ceilings (``tracker.pre_trade``: per minute, per day, per
order modifications) sit below those and are UNCALIBRATED proposals (docs/ARCHITECTURE.md section 14.2); they bind entries
only, so a risk-reducing order is never refused by an own ceiling, only by Kite's hard limits.

Broker reply states (docs/ARCHITECTURE.md section 14.3): a reject is recorded and never retried; 429 is a back-off, not a
reject; a timeout or a server error is SEND_UNKNOWN (the order book is searched by tag, nothing is re-sent blind); an
expired token, a static-IP refusal or a closed market HALT new orders. The wording of the static-IP and market-closed
errors is UNVERIFIED (not in the docs page): they are matched on plain words and any other 403 halts too."""
from __future__ import annotations

from bisect import bisect_left
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

KITE_RATE_DOC = {"url": "https://kite.trade/docs/connect/v3/exceptions/", "title": "Kite Connect v3: Exceptions and errors",
                 "retrieved": "2026-11-21"}
IST = timezone(timedelta(hours=5, minutes=30))
KITE_LIMITS = {"per_second": 10, "per_minute": 400, "per_day": 5000, "modifications_per_order": 25}   # CITED: KITE_RATE_DOC

RATE_SECOND, RATE_MINUTE, RATE_DAY = "RATE_PER_SECOND", "RATE_PER_MINUTE", "RATE_PER_DAY"
TEXT = {
    RATE_SECOND: "more orders in one second than the broker allows",
    RATE_MINUTE: "more orders in one minute than the limit allows",
    RATE_DAY: "more orders in one day than the limit allows",
}

# broker reply states
ACCEPTED, REJECTED, RATE_LIMITED = "ACCEPTED", "REJECTED", "RATE_LIMITED"
SEND_UNKNOWN, HALT_TOKEN, HALT_IP, HALT_MARKET_CLOSED = "SEND_UNKNOWN", "HALT_TOKEN", "HALT_IP", "HALT_MARKET_CLOSED"
HALTING = frozenset({HALT_TOKEN, HALT_IP, HALT_MARKET_CLOSED})
# Kite's exception types (the docs' list): a 400-class answer the broker gives to an order it will not take
REJECT_TYPES = frozenset({"OrderException", "InputException", "MarginException", "HoldingException", "UserException"})
UNKNOWN_TYPES = frozenset({"NetworkException", "DataException", "GeneralException"})


def _ist_day(at: datetime) -> Any:
    return at.astimezone(IST).date()


def _densest(events: list[datetime], at: datetime, window: timedelta) -> int:
    """The most events inside any one window of ``window`` length that contains ``at`` (events sorted, ``at`` among them)."""
    best = 0
    for start in events[bisect_left(events, at - window + timedelta(microseconds=1)):bisect_left(events, at + timedelta(microseconds=1))]:
        best = max(best, bisect_left(events, start + window) - bisect_left(events, start))
    return best


def plan(sent: Iterable[datetime], at: datetime, *, own: dict | None = None, entry: bool = True) -> tuple[str, str] | None:
    """May one more order go at ``at`` after the sends in ``sent``? None = yes; else (refusal code, plain reason).
    Kite's hard limits bind every order; ``own`` ({per_minute, per_day}) binds an ENTRY only (``entry`` False: risk-reducing)."""
    events = sorted([s for s in sent if s.tzinfo] + [at])
    limits = {RATE_SECOND: (timedelta(seconds=1), KITE_LIMITS["per_second"]),
              RATE_MINUTE: (timedelta(minutes=1), KITE_LIMITS["per_minute"])}
    day_count = sum(1 for e in events if _ist_day(e) == _ist_day(at))
    if day_count > KITE_LIMITS["per_day"]:
        return RATE_DAY, f"{day_count} orders in the day: the broker allows {KITE_LIMITS['per_day']} (Kite docs)"
    if entry and own:
        limits[RATE_MINUTE] = (timedelta(minutes=1), min(KITE_LIMITS["per_minute"], int(own.get("per_minute") or 0) or 10**9))
        own_day = int(own.get("per_day") or 0)
        if own_day and day_count > own_day:
            return RATE_DAY, f"{day_count} orders in the day: MarketMind's own ceiling is {own_day} (UNCALIBRATED)"
    for code, (window, limit) in limits.items():
        if _densest(events, at, window) > limit:
            return code, f"more than {limit} orders in {int(window.total_seconds())} s"
    return None


def modification_allowed(count: int, own_max: int | None = None) -> tuple[bool, str | None]:
    """May an order be modified once more? Kite: 25 modifications per order, then it must be cancelled and re-placed; the
    own ceiling (``tracker.pre_trade.max_modifications_per_order``, UNCALIBRATED) is lower."""
    limit = min(KITE_LIMITS["modifications_per_order"], own_max) if own_max else KITE_LIMITS["modifications_per_order"]
    if count >= limit:
        return False, f"{count} modifications already: the limit is {limit}; cancel and re-place instead"
    return True, None


def backoff_seconds(attempt: int, base: float = 1.0, cap: float = 30.0) -> float:
    """A 429 is a back-off, not a reject: wait base, 2 x base, 4 x base ... up to ``cap`` seconds (attempt counts from 1)."""
    return float(min(cap, base * (2 ** max(0, int(attempt) - 1))))


def classify_reply(status: int | None, error_type: str | None = None, message: str | None = None) -> dict:
    """What a broker answer means. ``status`` None = no answer (timeout, connection lost). Returns {state, retry,
    halt, note}: ``retry`` is only ever "back-off" (429) or "search by tag first" (unknown); a reject is never retried."""
    text = str(message or "").lower()
    kind = str(error_type or "")
    if status == 200 and not kind:
        return _reply(ACCEPTED, None, False, "the broker took the order")
    if status == 429:
        return _reply(RATE_LIMITED, "back-off", False, "rate limit: wait and slow down; not a reject")
    if status is None or status >= 500 or kind in UNKNOWN_TYPES:
        return _reply(SEND_UNKNOWN, "search by tag first", False,
                      "no answer or a server error: the order may exist; find it by its tag, never re-send blind")
    if status == 403 or kind == "TokenException":
        return _reply(HALT_TOKEN, None, True, "the session expired or was refused: new orders halt until the owner logs in")
    if "static ip" in text or ("ip" in text.split() and ("whitelist" in text or "allowed" in text)):
        return _reply(HALT_IP, None, True, "the broker refused the address: new orders halt (wording UNVERIFIED)")
    if "market" in text and "closed" in text:
        return _reply(HALT_MARKET_CLOSED, None, True, "the market is closed: new orders halt (wording UNVERIFIED)")
    if kind in REJECT_TYPES or 400 <= (status or 0) < 500:
        return _reply(REJECTED, None, False, "the broker refused this order: recorded, never retried")
    return _reply(SEND_UNKNOWN, "search by tag first", False, "an answer this module does not know: treated as unknown")


def _reply(state: str, retry: str | None, halt: bool, note: str) -> dict:
    return {"state": state, "retry": retry, "halt": halt, "note": note}


def reject_halt(reject_times: Iterable[datetime], now: datetime, *, count: int = 3, window_seconds: int = 600) -> bool:
    """Three rejects inside ten minutes halt the layer (docs/ARCHITECTURE.md section 14.3; UNCALIBRATED proposal)."""
    since = now - timedelta(seconds=window_seconds)
    return sum(1 for t in reject_times if since < t <= now) >= count
