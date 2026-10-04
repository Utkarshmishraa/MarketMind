from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
import sys
if sys.version_info >= (3, 11):
    from enum import StrEnum
else:
    from enum import Enum
    class StrEnum(str, Enum):
        pass


class Source(StrEnum):
    ATHENA = "ATHENA"
    INSIGHT = "INSIGHT"
    ZERODHA = "ZERODHA"
    FYERS = "FYERS"


class DataStatus(StrEnum):
    VALID = "VALID"
    STALE = "STALE"
    MISSING = "MISSING"
    INVALID = "INVALID"
    DISCONNECTED = "DISCONNECTED"
    DELAYED = "DELAYED"
    CONFLICT = "CONFLICT"
    UNCONFIGURED = "UNCONFIGURED"


class DataMode(StrEnum):
    LIVE = "LIVE"
    HISTORICAL = "HISTORICAL"
    SIMULATED = "SIMULATED"
    UNKNOWN = "UNKNOWN"


class TradingMode(StrEnum):
    SHADOW = "SHADOW"   # calculate everything, no alerts
    PAPER = "PAPER"     # generate alerts labelled [PAPER], track paper results
    ALERT = "ALERT"     # real decision-support Telegram alerts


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


class SetupState(StrEnum):
    NO_SETUP = "NO_SETUP"
    WATCHING = "WATCHING"
    SETUP_FORMING = "SETUP_FORMING"
    WATCH_CE = "WATCH_CE"
    WATCH_PE = "WATCH_PE"
    ARMED = "ARMED"
    ENTRY_TRIGGERED = "ENTRY_TRIGGERED"
    TRACKING = "TRACKING"
    INVALIDATED = "INVALIDATED"
    MISSED = "MISSED"
    CHASE_BLOCKED = "CHASE_BLOCKED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    CLOSED = "CLOSED"


class DirectionBias(StrEnum):
    CE_BIAS = "CE_BIAS"
    PE_BIAS = "PE_BIAS"
    NEUTRAL = "NEUTRAL"
    CONFLICT = "CONFLICT"
    NO_TRADE = "NO_TRADE"


class RiskDecision(StrEnum):
    ALLOWED = "ALLOWED"
    WAIT = "WAIT"
    BLOCKED = "BLOCKED"


def _require_aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")


def _require_finite(value: float, field: str) -> None:
    if not math.isfinite(value):
        raise ValueError(f"{field} must be finite")


@dataclass(frozen=True)
class ObservationMetadata:
    source: Source
    instrument: str
    observed_at: datetime
    received_at: datetime
    status: DataStatus
    mode: DataMode
    upstream_source: str | None = None
    provider_instrument: str | None = None
    event_id: str | None = None
    latency_ms: float | None = None

    def __post_init__(self) -> None:
        if not self.instrument.strip():
            raise ValueError("instrument must not be empty")
        _require_aware(self.observed_at, "observed_at")
        _require_aware(self.received_at, "received_at")
        if self.latency_ms is not None:
            _require_finite(self.latency_ms, "latency_ms")
            if self.latency_ms < 0:
                raise ValueError("latency_ms must not be negative")


@dataclass(frozen=True)
class CanonicalMarketSnapshot:
    metadata: ObservationMetadata
    price: float
    bid: float | None = None
    ask: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    previous_close: float | None = None
    volume: int | None = None

    def __post_init__(self) -> None:
        _require_finite(self.price, "price")
        if self.price <= 0:
            raise ValueError("price must be positive")
        for name in ("bid", "ask", "open", "high", "low", "previous_close"):
            value = getattr(self, name)
            if value is not None:
                _require_finite(value, name)
                if value < 0:
                    raise ValueError(f"{name} must not be negative")
        if self.bid is not None and self.ask is not None and self.bid > self.ask:
            raise ValueError("bid must not exceed ask")
        if self.volume is not None and self.volume < 0:
            raise ValueError("volume must not be negative")
