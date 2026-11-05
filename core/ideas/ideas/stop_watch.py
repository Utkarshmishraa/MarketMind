"""T-939 stop watch (pure): what one live option quote says about an ACTIVE idea's stop (T-1499: moved
from ideas/service.py unchanged; the pass methods that use it stay on IdeasService)."""
from __future__ import annotations

from datetime import datetime

from ideas.ideas import liquidity

# T-939: what one live option quote says about an ACTIVE staged idea's stop (work order only, never an exit by itself)
STOP_CROSSED, STOP_CLEAR, STOP_STALE, STOP_UNAVAILABLE = "CROSSED", "CLEAR", "STALE", "UNAVAILABLE"
_LIVE_QUOTE_SOURCES = liquidity._LIVE   # the option gate's own live-feed list (one source)


def _stamp(value) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else None


def stop_quote_state(stop: float | None, answer, now: datetime, max_age_s: float,
                     opened: datetime | None = None) -> dict:
    """T-939 (pure): the stop-watch verdict of one ACTIVE long-premium idea from its live quote ``answer`` (the
    (quote, reason) pair of liquidity.prefetch_contract_quotes, or None when no answer came back).

    CROSSED = a fresh live quote's last traded price is at or below the stop; CLEAR = fresh and above it;
    STALE = a quote older than ``max_age_s``, without a valid timestamp or not from a live feed; UNAVAILABLE = no
    quote or no last price. Fail closed: only CROSSED moves the underlying to the head of the armed lane, and even
    then the exit itself is still decided by the unchanged 1-minute bar rule (lifecycle.step_option: bar low <= stop,
    closed bars only), so a quote never closes an idea, changes a stop or invents a fill.
    T-2890 (live 5 Nov 09:15:00: an opening alert judged the previous session's premium): ``opened`` is today's session
    open (the caller's shared.session answer); a quote stamped before it, or whose own last trade time (Kite full mode
    lastTradeTime) is before it, is no trade of today: STALE, never CROSSED or CLEAR."""
    quote, reason = (answer if isinstance(answer, tuple) and len(answer) == 2 else (None, None))
    out = {"state": STOP_UNAVAILABLE, "ltp": None, "quote_at": None, "age_s": None, "source": None,
           "reason": reason or "no live quote was returned for this contract"}
    if not isinstance(quote, dict):
        return out
    out.update(source=quote.get("source"), reason=None)
    leg = quote.get("leg") if isinstance(quote.get("leg"), dict) else {}
    quoted = _stamp(quote.get("timestamp"))
    if quoted is None:
        return {**out, "state": STOP_STALE, "reason": "the quote has no valid timestamp"}
    age = (now - quoted).total_seconds()
    out.update(quote_at=quoted.isoformat(), age_s=round(age, 1))
    if quote.get("source") not in _LIVE_QUOTE_SOURCES:
        return {**out, "state": STOP_STALE, "reason": f"not a live feed (source {quote.get('source')})"}
    if age > max_age_s:
        return {**out, "state": STOP_STALE, "reason": f"the quote is {age:.0f}s old (limit {max_age_s:.0f}s)"}
    traded = _stamp(leg.get("lastTradeTime"))
    if opened is not None and (quoted < opened or (traded is not None and traded < opened)):
        return {**out, "state": STOP_STALE, "reason": "no trade in today's session yet (the price is the previous "
                                                      "session's)"}
    try:
        ltp = float(leg.get("lastPrice"))
    except (TypeError, ValueError):
        ltp = None
    if ltp is None or ltp != ltp or ltp <= 0:
        return {**out, "state": STOP_UNAVAILABLE, "reason": "the quote has no last traded price"}
    out["ltp"] = ltp
    if stop is None or stop <= 0:
        return {**out, "state": STOP_UNAVAILABLE, "reason": "the idea has no stop"}
    return {**out, "state": STOP_CROSSED if ltp <= stop else STOP_CLEAR}
