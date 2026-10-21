"""Indicator series over plain float lists. Each output index uses only inputs up to that index."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True, slots=True)   # T-1194: no per-bar __dict__ (the 1m caches hold ~100k bars in a session)
class Bar:
    ts: datetime  # bar open time, timezone-aware
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def session(self) -> date:
        return self.ts.astimezone(IST).date()


def bars_from_kite(rows: list[list]) -> list[Bar]:
    import re as _re
    bars = []
    for row in rows:
        ts_str = _re.sub(r'([+-])(\d{2})(\d{2})$', r'\1\2:\3', str(row[0]))
        ts = datetime.fromisoformat(ts_str)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=IST)
        bars.append(Bar(ts, float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])))
    return sorted(bars, key=lambda bar: bar.ts)


# T-369 (audit C-004, C-006) / T-958: ONE convention and ONE implementation for every consumer of this module (ideas,
# backtest, selection regime, early exit): market_contracts/indicators.py, the same maths signal_engine.indicators and
# orchestrator.indicators use:
#   EMA(n)    alpha = 2/(n+1), seeded with the SMA of the first n values, first value at index n-1.
#   RMA(n)    Wilder smoothing alpha = 1/n, seeded with the SMA of the first n values, first value at index n-1.
#   RSI(n)    Wilder: RMA of gains / RMA of losses over the n deltas; first value at index n; 100 when the loss
#             average is 0 (never None for "no losses").
#   ATR(n)    RMA of the true range (first TR = high - low); first value at index n-1.
#   MACD      EMA12 - EMA26, signal = EMA9 of the line seeded on its first 9 defined values (TA-Lib convention);
#             the histogram is defined from index 33.
# Warm-up gate: an output is None (never a partial / first-value-seeded number) before its first defined index.
# The old first-value seeding (pandas ewm adjust=False) differed from this by up to 32 NIFTY points (EMA200, 5m)
# for the first ~900 bars; see docs/designs/T-369-indicators.md.
# The ideas modules import ema / rsi / wilder / macd from market_contracts.indicators directly; only the two Bar-list
# adapters below live here.
from market_contracts import indicators as _mi  # noqa: E402


def atr(bars: list[Bar], period: int = 14) -> list[float | None]:
    """Wilder ATR(period); None before index period-1."""
    return _mi.atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], period)


def session_vwap(bars: list[Bar]) -> list[float | None]:
    """Cumulative VWAP that resets each IST session; None while volume is zero."""
    return _mi.session_vwap([b.high for b in bars], [b.low for b in bars], [b.close for b in bars],
                            [b.volume for b in bars], [b.session for b in bars])
