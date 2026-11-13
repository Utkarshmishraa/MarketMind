"""The market regime as read each morning (owner, 7 Nov 2026: "our system should perform similar in uptrend downtrend and
sideways market"): NIFTY's closed day EMA 9/20 and closed week EMA 9/20 (``shared.contracts.setup_evaluator.closed_day_week_trend``,
the one rule, days before the session only): both up = up (+1), both down = down (-1), otherwise sideways (0). It is known
that morning and it lags: it is the regime as read, not what the day then did. Read by the confidence label's nightly job.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Sequence

REGIME_TREND = {"average": "EMA", "fast": 9, "slow": 20}
REGIME_WORDS = {1.0: "up", 0.0: "sideways", -1.0: "down"}


def market_regime(closes: Sequence[tuple[date, float]], day: date) -> float:
    """+1 up, -1 down, 0 sideways, NaN when too few closed days and weeks are held."""
    from shared.contracts import setup_evaluator as af   # lazy: the research evaluator, as my_strategies reads it
    answer = af.closed_day_week_trend(closes, day, REGIME_TREND)
    return math.nan if answer is None else float(answer)
