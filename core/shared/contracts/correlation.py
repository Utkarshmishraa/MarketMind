"""The one correlation of two underlyings' daily returns (T-400.8 design docs/designs/T-400-risk-and-sizing.md 5.9; moved
here from ideas/exposure.py by T-3528 so the ideas entry card and the trades portfolio risk read use ONE rule).

* rho = the correlation of daily log returns of the two underlyings over the last N completed sessions of stored daily
  bars (N = risk_budget.yaml exposure.correlation_sessions, a method choice the caller writes in its output). Fewer bars
  -> rho UNAVAILABLE with the reason, never a guess;
* beta = the slope of one underlying's daily log returns on a reference's over the same window (cov / var of the
  reference): how far it moved, on average, for a 1 % move of the reference. MEASURED statistics, not a market rule.
Pure: no I/O, no clock. Information only (D-006): nothing here gates, sizes or orders."""
from __future__ import annotations

import math
from datetime import date

from shared.contracts.numeric import finite_number as _num


def log_returns(closes: list[float]) -> list[float]:
    vals = [c for c in (_num(x) for x in closes) if c is not None and c > 0]
    return [math.log(b / a) for a, b in zip(vals, vals[1:])]


def correlation(a: list[float], b: list[float]) -> float | None:
    n = min(len(a), len(b))
    if n < 2:
        return None
    a, b = a[-n:], b[-n:]
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return round(cov / math.sqrt(va * vb), 4)


def _window(closes_a: list[float] | None, closes_b: list[float] | None, sessions: int):
    """(returns a, returns b, None) over the last ``sessions`` sessions, or (None, None, reason)."""
    if not closes_a or not closes_b:
        return None, None, "stored daily bars unavailable"
    if len(closes_a) < sessions + 1 or len(closes_b) < sessions + 1:
        return None, None, f"fewer than {sessions} completed sessions of stored daily bars"
    ra, rb = log_returns(closes_a[-(sessions + 1):]), log_returns(closes_b[-(sessions + 1):])
    if len(ra) < sessions or len(rb) < sessions:
        return None, None, "a stored close is not a positive number"
    return ra, rb, None


def rho(closes_a: list[float] | None, closes_b: list[float] | None, sessions: int) -> tuple[float | None, str | None]:
    """Correlation of the last ``sessions`` daily log returns (needs sessions + 1 closes on each side, aligned by the
    caller on the same session dates). (None, reason) when there are fewer."""
    ra, rb, why = _window(closes_a, closes_b, sessions)
    if why:
        return None, why
    value = correlation(ra, rb)
    return (value, None) if value is not None else (None, "a series has no variation")


def beta(closes: list[float] | None, reference: list[float] | None, sessions: int) -> tuple[float | None, str | None]:
    """The slope of ``closes``' daily log returns on ``reference``'s over the last ``sessions`` sessions (aligned by
    the caller). (None, reason) when the window is short or the reference does not move."""
    ra, rb, why = _window(closes, reference, sessions)
    if why:
        return None, why
    n = len(rb)
    ma, mb = sum(ra) / n, sum(rb) / n
    var = sum((y - mb) ** 2 for y in rb)
    if var <= 0:
        return None, "the reference series has no variation"
    return round(sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / var, 4), None


def aligned_closes(series: dict[str, list[tuple[date, float]]]) -> dict[str, list[float]]:
    """Closes of each underlying on the sessions they all share (oldest first)."""
    if not series:
        return {}
    common = set.intersection(*(set(d for d, _ in s) for s in series.values()))
    return {k: [c for d, c in sorted(s) if d in common] for k, s in series.items()}
