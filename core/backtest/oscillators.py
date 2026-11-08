"""T-3249: the oscillators shared.contracts.indicators does not have yet: slow Stochastic, CCI and Williams %R. RESEARCH maths for the
nightly research rule library (backtest/tools/oscillator_rules.py); nothing live reads it.

Why here and not in shared.contracts.indicators (the one indicator module, owners.yaml ``indicators``): that file is an input of the backtest's
implementation version (backtest/core/gate_store.py IMPLEMENTATION_FILES), so any new function there throws away every backtest result and
rebuilds them (T-2641; the same reason ``backtest.alert_filter.dema`` lives beside the backtest). These three move into it, and this file is
deleted, at the next release that rebuilds the backtest anyway. Everything they share with the one module is called from it (SMA), never copied;
none of the names match the owners.yaml indicator family (ema / atr / rsi / vwap / wilder / rma), and none duplicates a function anywhere in core.

Conventions as shared.contracts.indicators: plain sequences oldest first, lists of the same length out, None before the first defined index and
wherever the value is undefined (a flat window), never a filler number. Windows are summed oldest first from 0.0.

Sources (the textbook definitions, named, not re-read on 8 Nov; the fixtures in tests/test_t3249_oscillator_rules.py are worked by hand):
* Stochastic(n, k, d) (George Lane; StockCharts ChartSchool "Stochastic Oscillator (Fast, Slow, and Full)"): raw %K =
  100 x (close - lowest low(n)) / (highest high(n) - lowest low(n)); the slow %K = SMA(k) of raw %K; %D = SMA(d) of the slow %K. Stochastic
  (14, 3, 3) is the slow / full stochastic. A flat window (highest = lowest) has no %K, and an SMA window holding an undefined value has none.
* CCI(n) (Donald Lambert, Commodities magazine 1980; StockCharts ChartSchool "Commodity Channel Index (CCI)"): typical price TP = (H + L + C) / 3;
  CCI = (TP - SMA(TP, n)) / (0.015 x mean absolute deviation of TP from that SMA over the same n bars). No CCI when the deviation is 0.
* Williams %R(n) (Larry Williams; StockCharts ChartSchool "Williams %R"): -100 x (highest high(n) - close) / (highest high(n) -
  lowest low(n)), from -100 (at the low) to 0 (at the high). None on a flat window.
"""
from __future__ import annotations

from typing import Optional, Sequence

from shared.contracts.indicators import sma


def _period(n: int) -> int:
    n = int(n)
    if n < 1:
        raise ValueError("period must be >= 1")
    return n


def _window_mean(values: Sequence[Optional[float]], n: int) -> list[Optional[float]]:
    """Mean of the last ``n`` values; None while any value of the window is None (same sum order as shared ``sma``)."""
    n = _period(n)
    out: list[Optional[float]] = [None] * len(values)
    for i in range(n - 1, len(values)):
        s = 0.0
        for j in range(i - n + 1, i + 1):
            v = values[j]
            if v is None:
                break
            s += v
        else:
            out[i] = s / n
    return out


def _range(highs: Sequence[float], lows: Sequence[float], n: int) -> tuple[list[Optional[float]], list[Optional[float]]]:
    """(highest high, lowest low) of the last ``n`` bars; None before index n-1."""
    n = _period(n)
    hh: list[Optional[float]] = [None] * len(highs)
    ll: list[Optional[float]] = [None] * len(lows)
    for i in range(n - 1, len(highs)):
        hh[i] = max(highs[i - n + 1:i + 1])
        ll[i] = min(lows[i - n + 1:i + 1])
    return hh, ll


def stochastic(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14, smooth_k: int = 3,
               d: int = 3) -> tuple[list[Optional[float]], list[Optional[float]]]:
    """(slow %K, %D) of Stochastic(period, smooth_k, d); first %K at index period + smooth_k - 2, first %D smooth_k + d - 2 bars later."""
    hh, ll = _range(highs, lows, period)
    raw: list[Optional[float]] = [None] * len(closes)
    for i, (h, low) in enumerate(zip(hh, ll)):
        if h is not None and h > low:
            raw[i] = 100.0 * (closes[i] - low) / (h - low)
    k = _window_mean(raw, smooth_k)
    return k, _window_mean(k, d)


def cci(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 20) -> list[Optional[float]]:
    """Lambert's CCI(period) with the 0.015 constant; first value at index period-1."""
    period = _period(period)
    tp = [(h + low + c) / 3.0 for h, low, c in zip(highs, lows, closes)]
    mid = sma(tp, period)
    out: list[Optional[float]] = [None] * len(tp)
    for i in range(period - 1, len(tp)):
        m = mid[i]
        dev = 0.0
        for j in range(i - period + 1, i + 1):
            dev += abs(tp[j] - m)
        dev /= period
        if dev > 0:
            out[i] = (tp[i] - m) / (0.015 * dev)
    return out


def williams_r(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14) -> list[Optional[float]]:
    """Williams %R(period), -100..0; first value at index period-1."""
    hh, ll = _range(highs, lows, period)
    out: list[Optional[float]] = [None] * len(closes)
    for i, (h, low) in enumerate(zip(hh, ll)):
        if h is not None and h > low:
            out[i] = -100.0 * (h - closes[i]) / (h - low)
    return out
