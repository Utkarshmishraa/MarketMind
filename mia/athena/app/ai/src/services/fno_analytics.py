from __future__ import annotations

from typing import Literal

FuturesBuildup = Literal[
    "LONG_BUILDUP",
    "SHORT_BUILDUP",
    "SHORT_COVERING",
    "LONG_UNWINDING",
    "NEUTRAL",
]


def classify_futures_buildup(
    *,
    price_change_percent: float,
    open_interest_change: int,
) -> FuturesBuildup:
    """Classify futures positioning from price and OI direction only."""
    price_up = price_change_percent > 0
    price_down = price_change_percent < 0
    oi_up = open_interest_change > 0
    oi_down = open_interest_change < 0

    if price_up and oi_up:
        return "LONG_BUILDUP"
    if price_down and oi_up:
        return "SHORT_BUILDUP"
    if price_up and oi_down:
        return "SHORT_COVERING"
    if price_down and oi_down:
        return "LONG_UNWINDING"
    return "NEUTRAL"


def detect_unusual_activity(
    *,
    volume: int,
    average_volume: int,
    open_interest_change_percent: float,
    implied_volatility_change: float,
    volume_multiple_threshold: float = 2.0,
    oi_change_threshold: float = 25.0,
    iv_change_threshold: float = 2.0,
) -> list[str]:
    """Return evidence labels; interpretation remains a downstream concern."""
    observations: list[str] = []
    if average_volume > 0 and volume >= average_volume * volume_multiple_threshold:
        observations.append("UNUSUAL_VOLUME")
    if abs(open_interest_change_percent) >= oi_change_threshold:
        observations.append("UNUSUAL_OI_CHANGE")
    if abs(implied_volatility_change) >= iv_change_threshold:
        observations.append("IV_SPIKE" if implied_volatility_change > 0 else "IV_CRUSH")
    return observations
