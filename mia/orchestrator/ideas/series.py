"""Indicator series over plain float lists. Each output index uses only inputs up to that index."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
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


# T-369 (audit C-004, C-006): ONE convention for every consumer of this module (ideas, backtest, selection regime,
# early exit), the same as signal_engine.indicators and orchestrator.indicators:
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


def _sma_seeded(values: list[float], period: int, alpha: float) -> list[float | None]:
    if period < 1:
        raise ValueError("period must be >= 1")
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    current = sum(values[:period]) / period
    out[period - 1] = current
    for i in range(period, len(values)):
        current = current + alpha * (values[i] - current)
        out[i] = current
    return out


def ema(values: list[float], span: int) -> list[float | None]:
    """EMA(span), SMA-seeded; None before index span-1."""
    return _sma_seeded(values, span, 2 / (span + 1))


def wilder(values: list[float], period: int) -> list[float | None]:
    """Wilder RMA(period) (alpha 1/period), SMA-seeded; None before index period-1."""
    return _sma_seeded(values, period, 1 / period)


def rsi(closes: list[float], period: int = 14) -> list[float | None]:
    """Wilder RSI(period); None before index period; 100 when the average loss is 0."""
    deltas = [b - a for a, b in zip(closes, closes[1:])]
    gains = wilder([max(d, 0.0) for d in deltas], period)
    losses = wilder([max(-d, 0.0) for d in deltas], period)
    out: list[float | None] = [None]
    for gain, loss in zip(gains, losses):
        if gain is None or loss is None:
            out.append(None)
        else:
            out.append(100.0 if loss == 0 else 100 - 100 / (1 + gain / loss))
    return out


def true_range(bars: list[Bar]) -> list[float]:
    out = []
    for i, bar in enumerate(bars):
        prev = bars[i - 1].close if i else bar.close
        out.append(max(bar.high - bar.low, abs(bar.high - prev), abs(bar.low - prev)))
    return out


def atr(bars: list[Bar], period: int = 14) -> list[float | None]:
    """Wilder ATR(period); None before index period-1."""
    return wilder(true_range(bars), period)


def macd_histogram(closes: list[float]) -> list[float | None]:
    """MACD(12,26,9) histogram, TA-Lib convention; None before index 33."""
    fast, slow = ema(closes, 12), ema(closes, 26)
    line = [a - b if a is not None and b is not None else None for a, b in zip(fast, slow)]
    first = next((i for i, v in enumerate(line) if v is not None), None)
    out: list[float | None] = [None] * len(closes)
    if first is None:
        return out
    signal = ema([v for v in line[first:]], 9)
    for i, s in enumerate(signal, start=first):
        out[i] = line[i] - s if s is not None else None
    return out


def session_vwap(bars: list[Bar]) -> list[float | None]:
    """Cumulative VWAP that resets each IST session; None while volume is zero."""
    out: list[float | None] = []
    session, pv, vol = None, 0.0, 0.0
    for bar in bars:
        if bar.session != session:
            session, pv, vol = bar.session, 0.0, 0.0
        typical = (bar.high + bar.low + bar.close) / 3
        pv += typical * bar.volume
        vol += bar.volume
        out.append(pv / vol if vol > 0 else None)
    return out
