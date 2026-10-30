from __future__ import annotations

import sys
if sys.version_info >= (3, 11):
    from enum import StrEnum
else:
    from enum import Enum
    class StrEnum(str, Enum):
        pass


class Source(StrEnum):
    INSIGHT = "INSIGHT"
    ZERODHA = "ZERODHA"


class DataStatus(StrEnum):
    VALID = "VALID"
    STALE = "STALE"
    MISSING = "MISSING"
    INVALID = "INVALID"
    DISCONNECTED = "DISCONNECTED"
    DELAYED = "DELAYED"
    CONFLICT = "CONFLICT"
    UNCONFIGURED = "UNCONFIGURED"


class MarketRegime(StrEnum):
    TRENDING_BULLISH = "TRENDING_BULLISH"
    TRENDING_BEARISH = "TRENDING_BEARISH"
    RANGE_BOUND = "RANGE_BOUND"
    BREAKOUT_FORMING = "BREAKOUT_FORMING"
    BREAKOUT = "BREAKOUT"
    BREAKDOWN_FORMING = "BREAKDOWN_FORMING"
    BREAKDOWN = "BREAKDOWN"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    LOW_VOLATILITY = "LOW_VOLATILITY"
    UNCERTAIN = "UNCERTAIN"
    EVENT_RISK = "EVENT_RISK"
