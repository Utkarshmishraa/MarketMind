"""T-3777: the event move check (slice: the pure maths and the record; the chain read, the event clock and the past-event
dates come after). RESEARCH / UNCALIBRATED, decision support only, never a gate.

For an upcoming event (results, a board meeting) of a name: the move its options imply = the at-the-money straddle's price over
the spot, in percent (the ticket's definition: the market's price of the move to the session after the event), set next to what
the SAME name actually moved on its past events of the same class (the absolute close-to-close move across the event: the last
close before it to the first close after it, as a percent). After each event the pair (implied, realised) is stored and the
record says how often the implied move was larger than the realised one ("implied over-stated the move 7 of 10 times").

Past event dates are missing before December 2026 (config/event_calendar.yaml starts then): without them the realised side is
UNAVAILABLE with that reason, never a guess; they have to be sourced from the exchange's board-meeting and results archives
after a dated terms check (primary source, D-004). A record under ``MIN_PAIRS`` pairs says so and shows no share.
"""
from __future__ import annotations

from statistics import median

from backtest.research.time_profile import quantile

LABEL = ("RESEARCH / UNCALIBRATED: what the options imply for an event against what this name moved on its own past events; "
         "an at-the-money straddle is a market price, not a forecast")
MIN_PAST_EVENTS = 4    # UNCALIBRATED: fewer past events of the class give no typical move
MIN_PAIRS = 5          # UNCALIBRATED: fewer stored (implied, realised) pairs give no record
UNAVAILABLE_WORDS = "UNAVAILABLE: no dated past events for this name and class (the event calendar starts in December 2026)"


def implied_move_pct(straddle: float | None, spot: float | None) -> float | None:
    """The at-the-money straddle's price over the spot, in percent. None when either is missing or not positive."""
    if not straddle or not spot or straddle <= 0 or spot <= 0:
        return None
    return straddle / spot * 100.0


def realised_move_pct(close_before: float | None, close_after: float | None) -> float | None:
    """The absolute percent move from the last close before the event to the first close after it."""
    if not close_before or close_after is None or close_before <= 0:
        return None
    return abs(close_after - close_before) / close_before * 100.0


def check(implied_pct: float | None, past_realised_pct: list[float]) -> dict:
    """The implied move beside the typical realised move on past events of the class (median and 75th percentile, n)."""
    past = [p for p in past_realised_pct if p is not None]
    base = {"label": LABEL, "implied_pct": None if implied_pct is None else round(implied_pct, 2), "past_events": len(past)}
    if implied_pct is None:
        return {**base, "state": "UNAVAILABLE", "words": "UNAVAILABLE: no chain straddle for this name yet"}
    if not past:
        return {**base, "state": "UNAVAILABLE", "words": UNAVAILABLE_WORDS}
    if len(past) < MIN_PAST_EVENTS:
        return {**base, "state": "TOO FEW", "words": f"too few past events ({len(past)} of {MIN_PAST_EVENTS}) to read a typical move"}
    med, p75 = median(past), quantile(past, 75)
    return {**base, "state": "OK", "median_realised_pct": round(med, 2), "p75_realised_pct": round(p75, 2),
            "words": (f"the options imply {implied_pct:.1f}%; on its last {len(past)} events of this kind it moved "
                      f"{med:.1f}% (middle) and {p75:.1f}% (upper quarter)")}


def record(pairs: list[dict]) -> dict:
    """``pairs``: {"implied_pct", "realised_pct"} stored after each event. The share of events whose implied move was larger
    than the realised one, as a plain line; under ``MIN_PAIRS`` pairs no share is shown."""
    done = [p for p in pairs if p.get("implied_pct") is not None and p.get("realised_pct") is not None]
    n = len(done)
    over = sum(1 for p in done if p["implied_pct"] > p["realised_pct"])
    if n < MIN_PAIRS:
        return {"label": LABEL, "events": n, "over_stated": over, "line": f"not enough events yet ({n} of {MIN_PAIRS})"}
    return {"label": LABEL, "events": n, "over_stated": over, "under_stated": sum(1 for p in done if p["implied_pct"] < p["realised_pct"]),
            "line": f"implied over-stated the move {over} of {n} times"}
