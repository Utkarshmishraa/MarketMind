"""The market regime as read each morning (ideas/ideas/market_regime.py): NIFTY's closed day and week EMA 9/20, days
before the session only. SIMULATED closes."""
from __future__ import annotations

import math
from datetime import date, timedelta

from ideas.ideas.market_regime import REGIME_WORDS, market_regime


def _days(start: date, n: int, step: float) -> list[tuple[date, float]]:
    out, value, day = [], 1000.0, start
    while len(out) < n:
        if day.weekday() < 5:
            out.append((day, value))
            value += step
        day += timedelta(days=1)
    return out


def test_the_regime_reads_days_before_the_session_only():
    up = _days(date(2025, 1, 1), 300, 1.0)
    day = up[-1][0] + timedelta(days=7)
    assert market_regime(up, day) == 1.0
    assert market_regime(_days(date(2025, 1, 1), 300, -1.0), day) == -1.0
    assert math.isnan(market_regime(up[:5], day))
    poisoned = up + [(day, 1.0), (day + timedelta(days=1), 1.0)]   # the session itself and later prove nothing
    assert market_regime(poisoned, day) == 1.0


def test_day_and_week_disagreeing_is_sideways():
    fall = _days(date(2025, 1, 1), 300, 1.0)
    turned = fall + [(fall[-1][0] + timedelta(days=k + 1), fall[-1][1] - 12 * (k + 1)) for k in range(7)]
    assert market_regime(turned, turned[-1][0] + timedelta(days=1)) == 0.0
    assert REGIME_WORDS[0.0] == "sideways"
