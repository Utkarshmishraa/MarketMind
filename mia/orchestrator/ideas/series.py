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


def ema(values: list[float], span: int) -> list[float]:
    k = 2 / (span + 1)
    out: list[float] = []
    for value in values:
        out.append(value if not out else out[-1] + k * (value - out[-1]))
    return out


def wilder(values: list[float], period: int) -> list[float]:
    alpha = 1 / period
    out: list[float] = []
    for value in values:
        out.append(value if not out else out[-1] + alpha * (value - out[-1]))
    return out


def rsi(closes: list[float], period: int = 14) -> list[float | None]:
    deltas = [0.0] + [b - a for a, b in zip(closes, closes[1:])]
    gains = wilder([max(d, 0.0) for d in deltas], period)
    losses = wilder([max(-d, 0.0) for d in deltas], period)
    return [None if loss == 0 else 100 - 100 / (1 + gain / loss) for gain, loss in zip(gains, losses)]


def true_range(bars: list[Bar]) -> list[float]:
    out = []
    for i, bar in enumerate(bars):
        prev = bars[i - 1].close if i else bar.close
        out.append(max(bar.high - bar.low, abs(bar.high - prev), abs(bar.low - prev)))
    return out


def atr(bars: list[Bar], period: int = 14) -> list[float]:
    return wilder(true_range(bars), period)


def macd_histogram(closes: list[float]) -> list[float]:
    line = [a - b for a, b in zip(ema(closes, 12), ema(closes, 26))]
    return [a - b for a, b in zip(line, ema(line, 9))]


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
