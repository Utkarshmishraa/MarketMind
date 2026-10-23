"""The one at-the-money strike rule (T-964 / T-967), shared by market-data, decisions, the backtest and the signal
engine (T-1250: moved here from insight_data.options so decisions, jobs and live-signals no longer import the
market-data service, and the signal engine's mirror copy is gone). Pure, no I/O.

"ATM" is the strike closest to the underlying price (SEBI/exchange usage: "option series having strike price closest
to the [reference price]"). Neither NSE's F&O strike-scheme circulars (checked 17 Oct 2026: NSE/CD/58052 22 Aug 2023,
https://archives.nseindia.com/content/circulars/CD58052.pdf, and the consolidated F&O circular it modifies) nor SEBI name a single ATM when the price sits exactly midway between two
strikes, so the tie rule is OUR documented convention: ROUND HALF UP -- a tie goes to the HIGHER strike (spot 24575,
step 50 -> 24600; spot 24525 -> 24550). It replaces Python round()'s half-to-even, which sent ties up or down depending
on parity (24575 -> 24600 but 24525 -> 24500), and the nearest-by-min copies whose tie depended on list order.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal

ATM_TIE_RULE = "ROUND_HALF_UP (equidistant spot -> higher strike); MarketMind convention, no NSE/SEBI tie rule published"


def _finite(value):
    """A finite int / float (never a bool or a string), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def atm_strike(spot: float, step: float) -> float:
    """Strike grid point closest to ``spot`` on a ``step`` grid; an exact midpoint goes to the higher strike."""
    units = (Decimal(repr(float(spot))) / Decimal(repr(float(step)))).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return float(units * Decimal(repr(float(step))))


def atm_from_strikes(spot: float, strikes) -> float | None:
    """Listed strike closest to ``spot`` with the same tie rule as atm_strike (equidistant -> the higher strike).

    For callers that hold the listed strikes rather than a step (a recorded chain, a partial window). None when
    there are no finite strikes or no finite spot."""
    s = _finite(spot)
    listed = [float(k) for k in (strikes or []) if _finite(k) is not None]
    if s is None or not listed:
        return None
    return min(listed, key=lambda k: (round(abs(k - s), 9), -k))
