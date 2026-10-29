"""Shared frozen dataclasses of the signal engine (design section 3.3). No logic."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

Side = Literal["CE", "PE"]
TF = Literal["1m", "5m", "15m", "60m"]


@dataclass(frozen=True, slots=True)
class Tick:
    token: int
    symbol: str
    ts_exchange: Optional[datetime]      # tz-aware UTC; None if the packet had none
    ts_recv: datetime                    # tz-aware UTC, local clock
    ltp: float
    volume_cum: Optional[int]            # day cumulative volume_traded; None for indices
    ltq: Optional[int]
    prev_close: Optional[float]          # packet ohlc.close = previous session close
    # T-2275: the contract's own last trade (Kite full-mode tick ``last_trade_time``, quote packet bytes 44-48), tz-aware
    # UTC like ts_exchange; None when the packet had none (ltp/quote mode, indices) and on tapes written before it.
    last_trade_time: Optional[datetime] = None


@dataclass(frozen=True, slots=True)
class Bar:
    symbol: str
    tf: TF
    ts_open: datetime                    # tz-aware IST, bucket start (09:15-anchored)
    o: float
    h: float
    l: float
    c: float
    v: int
    source: Literal["TICKS", "HIST", "HIST_BACKFILL"]
    n_ticks: int = 0
    complete: bool = True                # False for explicitly requested partial aggregates


@dataclass(frozen=True, slots=True)
class Snapshot:                          # indicators as of one CLOSED bar
    ts_open: datetime
    close: float
    ema9: Optional[float]
    ema21: Optional[float]
    ema44: Optional[float]
    ema200: Optional[float]
    rsi14: Optional[float]
    atr14: Optional[float]
    vol_ma20_prev: Optional[float]       # SMA of the 20 bars BEFORE this bar (excludes it)
    warm: bool                           # every period fully seeded (>= warmup_bars_multiple * period bars)


@dataclass(frozen=True, slots=True)
class Condition:
    id: str                              # e.g. "macro_ema200_15m"
    label: str                           # human sentence with values
    ok: Optional[bool]                   # None = unknown (warm-up/missing data) -> counts as NOT satisfied
    value: Optional[float]
    threshold: Optional[float]


@dataclass(frozen=True, slots=True)
class MarketContext:
    symbol: str
    ts_close: datetime                   # close time of bar5 (IST, tz-aware)
    bar5: Bar
    prev5: Optional[Bar]
    snaps5: tuple[Snapshot, ...]         # last >= arm_lookback_bars+1 closed 5m snapshots, oldest first; [-1] is bar5
    snap15: Optional[Snapshot]
    snap60: Optional[Snapshot]           # latest CLOSED 15m / 60m
    pdc: Optional[float]
    bars5: tuple[Bar, ...]               # same window as snaps5
    gap_open: bool                       # data gap not yet back-filled for this symbol
    volume_known: bool
    # T-312 price-action pre-filter of THIS closed bar: {"enabled", "ce", "pe" (True/False/None=unknown), "change_pct", "tag",
    # "min_move_pct", "require_tag"}; None = not supplied (rules unchanged). Built by scanner.prefilter_for.
    prefilter: Optional[dict] = None


@dataclass
class SymbolState:
    symbol: str
    state: Literal["WATCH", "ARMED", "TRIGGERED", "COOLDOWN"] = "WATCH"
    side: Optional[Side] = None
    armed_at: Optional[datetime] = None
    armed_bars: int = 0
    touch_extreme: Optional[float] = None      # CE: lowest low since arming; PE: highest high
    zone_visited: bool = False
    cooldown_until: Optional[datetime] = None
    signals_today: int = 0
    session: Optional[str] = None
    reason: str = ""                           # last decisive reason, shown in /state


@dataclass(frozen=True, slots=True)
class Transition:
    symbol: str
    at: datetime
    frm: str
    to: str
    side: Optional[Side]
    reason: str
    conditions: tuple[Condition, ...]


@dataclass(frozen=True, slots=True)
class Signal:
    signal_id: str                       # sha256(symbol|side|session|bar5.ts_open)[:16]
    symbol: str
    token: int
    side: Side
    session: str                         # "2026-10-06"
    trigger_bar: Bar
    trigger_close: float
    invalidation: float
    pdc: Optional[float]
    conditions: tuple[Condition, ...]
    config_hash: str
    data_quality: dict = field(default_factory=dict)   # {"gap_open": False, "bar_sources": {"5m": "TICKS"}, "warm": True}
    family: str = "INTRADAY_44EMA_PULLBACK"           # strategy_lab research families: always observe-only
