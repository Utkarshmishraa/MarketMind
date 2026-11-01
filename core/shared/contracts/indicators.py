"""The ONE Python implementation of the technical-indicator maths (T-958, architecture spec 2.2, audit W1-C).

Every service imports these functions instead of keeping its own copy: the signal engine (its numba kernels and
streaming ``IndicatorSeries`` are accelerators held bit-for-bit / 1e-9 to this module), the Orchestrator technical
pipeline and ideas engine, the Orchestrator chart route, and the server's research, holdings and chart services
(through the numpy/pandas adapter ``broker/src/services/wilder_indicators.py``). The guard
``tests/ops/test_t1180_no_new_domain_copies.py`` fails when a new copy appears.

Pure Python, standard library only (every image and every test environment can import it; no numpy).

Conventions (the T-369 indicator audit, independent oracle core/tests/fixtures/indicator_oracle.py):
* Inputs are plain sequences of finite numbers, oldest first. Outputs are lists of the same length with ``None``
  before the first defined index (a warm-up value is never a partial or first-value-seeded number, never 0).
* SMA(n): mean of the last n values, each window summed oldest-first; first value at index n-1.
* EMA(n): alpha = 2/(n+1), seeded with the SMA of the first n values (StockCharts / TA-Lib convention), then
  ``alpha*x + (1-alpha)*prev``; first value at index n-1.
* RMA(n) (Wilder smoothing): alpha = 1/n, seeded with the SMA of the first n values, then ``(prev*(n-1) + x)/n``.
* True range: max(H-L, |H-prevC|, |L-prevC|); the first bar's TR is H-L.
* ATR(n): RMA of the true range; first value at index n-1.
* RSI(n): Wilder; RMA of gains / RMA of losses over the n deltas; first value at index n. When the average loss is 0
  the RSI is 100.0 (all gains AND a flat window: the one flat-price rule, Wilder / Pine ``ta.rsi`` / the oracle).
* MACD(12,26,9): line = EMA12 - EMA26; signal = EMA9 of the line seeded on its first 9 defined values (TA-Lib);
  histogram = line - signal, first defined at index 33.
* Bollinger(n, k): middle = SMA(n), bands = middle +/- k x POPULATION standard deviation (ddof=0) of the same window.
* VWAP: typical price (H+L+C)/3 weighted by volume; None while the cumulative volume is 0 (an index has no volume:
  VWAP is unavailable, never faked). ``session_vwap`` resets whenever the session key changes.
* Supertrend(p, m): Wilder ATR(p); bands hl2 +/- m x ATR seeded at bar p-1; the final upper band only narrows while
  the previous close stays at or under it (the lower band mirrored), otherwise it resets to the basic band; the
  direction flips when the close crosses the CURRENT final band (T-875, Pine ``ta.supertrend``); exposed from bar 2p.
* ADX(n): Wilder summed smoothing of TR/+DM/-DM, DX averaged over its first n values, then Wilder-smoothed; first
  value at index 2n-1 (TA-Lib lookback).

Operation order is fixed (seeds summed left to right from 0.0) so callers that compare bit for bit stay equal.
"""
from __future__ import annotations

import math
from typing import Hashable, Optional, Sequence


def _check(period: int) -> int:
    period = int(period)
    if period < 1:
        raise ValueError("period must be >= 1")
    return period


# --------------------------------------------------------------------------- moving averages


def sma(values: Sequence[float], period: int) -> list[Optional[float]]:
    """Simple moving average; None before index period-1 (never a shorter window)."""
    period = _check(period)
    n = len(values)
    out: list[Optional[float]] = [None] * n
    for i in range(period - 1, n):
        s = 0.0
        for j in range(i - period + 1, i + 1):
            s += values[j]
        out[i] = s / period
    return out


def ema(values: Sequence[float], period: int) -> list[Optional[float]]:
    """EMA(period), SMA-seeded; None before index period-1."""
    period = _check(period)
    n = len(values)
    out: list[Optional[float]] = [None] * n
    if n < period:
        return out
    alpha = 2.0 / (period + 1)
    s = 0.0
    for i in range(period):
        s += values[i]
    cur = s / period
    out[period - 1] = cur
    for i in range(period, n):
        cur = alpha * values[i] + (1.0 - alpha) * cur
        out[i] = cur
    return out


def rma(values: Sequence[float], period: int) -> list[Optional[float]]:
    """Wilder RMA(period) (alpha 1/period), SMA-seeded; None before index period-1."""
    period = _check(period)
    n = len(values)
    out: list[Optional[float]] = [None] * n
    if n < period:
        return out
    s = 0.0
    for i in range(period):
        s += values[i]
    cur = s / period
    out[period - 1] = cur
    for i in range(period, n):
        cur = (cur * (period - 1) + values[i]) / period
        out[i] = cur
    return out


wilder = rma  # the name the ideas engine uses


# --------------------------------------------------------------------------- range / volatility


def true_range(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]) -> list[float]:
    """TR per bar; the first bar's TR is high - low."""
    n = len(closes)
    out: list[float] = []
    for i in range(n):
        h, low = highs[i], lows[i]
        if i == 0:
            out.append(h - low)
            continue
        pc = closes[i - 1]
        m = h - low
        b = abs(h - pc)
        c = abs(low - pc)
        if b > m:
            m = b
        if c > m:
            m = c
        out.append(m)
    return out


def atr(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
        period: int = 14) -> list[Optional[float]]:
    """Wilder ATR(period); None before index period-1."""
    return rma(true_range(highs, lows, closes), period)


# --------------------------------------------------------------------------- momentum


def rsi_value(avg_gain: float, avg_loss: float) -> float:
    """RSI from the two Wilder averages; 100.0 when the average loss is 0 (flat or all gains)."""
    if avg_loss == 0.0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def rsi_core(closes: Sequence[float], period: int = 14):
    """(rsi list, final average gain, final average loss); the averages are None while not seeded."""
    period = _check(period)
    n = len(closes)
    out: list[Optional[float]] = [None] * n
    if n <= period:
        return out, None, None
    sg = 0.0
    sl = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        sg += d if d > 0.0 else 0.0
        sl += -d if d < 0.0 else 0.0
    ag = sg / period
    al = sl / period
    out[period] = rsi_value(ag, al)
    for i in range(period + 1, n):
        d = closes[i] - closes[i - 1]
        g = d if d > 0.0 else 0.0
        loss = -d if d < 0.0 else 0.0
        ag = (ag * (period - 1) + g) / period
        al = (al * (period - 1) + loss) / period
        out[i] = rsi_value(ag, al)
    return out, ag, al


def rsi(closes: Sequence[float], period: int = 14) -> list[Optional[float]]:
    """Wilder RSI(period); None before index period."""
    return rsi_core(closes, period)[0]


def macd(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9):
    """(line, signal, histogram) lists, TA-Lib convention (see the module docstring)."""
    f, s = ema(closes, fast), ema(closes, slow)
    line: list[Optional[float]] = [a - b if a is not None and b is not None else None for a, b in zip(f, s)]
    sig: list[Optional[float]] = [None] * len(line)
    first = next((i for i, v in enumerate(line) if v is not None), None)
    if first is not None:
        for i, v in enumerate(ema(line[first:], signal), start=first):
            sig[i] = v
    hist = [a - b if a is not None and b is not None else None for a, b in zip(line, sig)]
    return line, sig, hist


def roc(closes: Sequence[float], period: int = 14) -> Optional[float]:
    """Rate of change of the last close over ``period`` bars, in percent; None without enough bars or a zero base."""
    period = _check(period)
    if len(closes) <= period:
        return None
    base = closes[-(period + 1)]
    if base == 0.0:
        return None
    return (closes[-1] - base) / base * 100.0


# --------------------------------------------------------------------------- bands


def bollinger(closes: Sequence[float], period: int = 20, k: float = 2.0):
    """(middle, upper, lower) lists; population standard deviation (ddof=0); None before index period-1."""
    period = _check(period)
    n = len(closes)
    mid: list[Optional[float]] = [None] * n
    up: list[Optional[float]] = [None] * n
    lo: list[Optional[float]] = [None] * n
    for i in range(period - 1, n):
        s = 0.0
        for j in range(i - period + 1, i + 1):
            s += closes[j]
        m = s / period
        v = 0.0
        for j in range(i - period + 1, i + 1):
            v += (closes[j] - m) ** 2
        sd = math.sqrt(v / period)
        mid[i], up[i], lo[i] = m, m + k * sd, m - k * sd
    return mid, up, lo


# --------------------------------------------------------------------------- volume-weighted price


def vwap_sigma(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
               volumes: Sequence[float]) -> Optional[tuple[float, float]]:
    """(VWAP, volume-weighted standard deviation of the typical price) over all bars given; None at zero volume."""
    total = 0.0
    for v in volumes:
        total += v
    if total == 0:
        return None
    typical = [(highs[i] + lows[i] + closes[i]) / 3.0 for i in range(len(closes))]
    pv = 0.0
    for t, v in zip(typical, volumes):
        pv += t * v
    vw = pv / total
    var = 0.0
    for t, v in zip(typical, volumes):
        var += v * (t - vw) ** 2
    return vw, math.sqrt(var / total)


def vwap(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
         volumes: Sequence[float]) -> Optional[float]:
    """VWAP of the bars given (the caller passes one session); None at zero volume."""
    out = vwap_sigma(highs, lows, closes, volumes)
    return None if out is None else out[0]


def session_vwap(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], volumes: Sequence[float],
                 sessions: Sequence[Hashable]) -> list[Optional[float]]:
    """Cumulative VWAP that resets whenever ``sessions[i]`` changes (the IST trading date); None while volume is 0."""
    out: list[Optional[float]] = []
    current: object = object()
    pv = vol = 0.0
    for i in range(len(closes)):
        if sessions[i] != current:
            current, pv, vol = sessions[i], 0.0, 0.0
        v = volumes[i] or 0.0
        pv += (highs[i] + lows[i] + closes[i]) / 3.0 * v
        vol += v
        out.append(pv / vol if vol > 0 else None)
    return out


# --------------------------------------------------------------------------- trend


def supertrend(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int,
               multiplier: float):
    """(line, direction, crossover) lists, None before bar 2 x period. direction 1 = line under price (bullish),
    -1 = over; crossover is True on the bar whose direction differs from the bar before (the recursion's direction
    runs from bar period-1, so the first exposed bar's crossover is still exact). T-880: no default period or
    multiplier (the 16 Oct audit found an uncited 7 / 3 here): each caller names its own (the ideas snapshot from the
    indicator settings file, the holdings page its documented 10 / 3, studies their grids). This function reads no
    configuration, so it adds no file to the backtest fingerprint."""
    period = _check(period)
    n = len(closes)
    line: list[Optional[float]] = [None] * n
    direction: list[Optional[int]] = [None] * n
    crossover: list[Optional[bool]] = [None] * n
    first, valid = period - 1, period * 2
    if n <= valid:
        return line, direction, crossover
    a = atr(highs, lows, closes, period)
    hl2 = (highs[first] + lows[first]) / 2.0
    fu, fl = hl2 + multiplier * a[first], hl2 - multiplier * a[first]
    d = 1 if closes[first] >= fl else -1
    for i in range(first + 1, n):
        hl2 = (highs[i] + lows[i]) / 2.0
        bu, bl = hl2 + multiplier * a[i], hl2 - multiplier * a[i]
        prev_close = closes[i - 1]
        fu = min(bu, fu) if prev_close <= fu else bu
        fl = max(bl, fl) if prev_close >= fl else bl
        prev_d = d
        if d == -1 and closes[i] > fu:
            d = 1
        elif d == 1 and closes[i] < fl:
            d = -1
        if i >= valid:
            line[i], direction[i], crossover[i] = (fl if d == 1 else fu), d, d != prev_d
    return line, direction, crossover


def adx(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
        period: int = 14) -> list[Optional[float]]:
    """Wilder ADX(period); first value at index 2 x period - 1 (TA-Lib lookback 2n-1: n DX values, the first at bar n).
    T-2495: was ``n < 2 x period + 1``, so a series of exactly 2 x period bars had no ADX although its last bar has one."""
    period = _check(period)
    n = len(closes)
    out: list[Optional[float]] = [None] * n
    if n < 2 * period:
        return out
    tr, pdm, mdm = [], [], []
    for i in range(1, n):
        up, dn = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    st, sp, sm = sum(tr[:period]), sum(pdm[:period]), sum(mdm[:period])
    dx: list[tuple[int, float]] = []
    for k in range(period - 1, len(tr)):
        if k > period - 1:
            st = st - st / period + tr[k]
            sp = sp - sp / period + pdm[k]
            sm = sm - sm / period + mdm[k]
        pdi = 100 * sp / st if st else 0.0
        mdi = 100 * sm / st if st else 0.0
        dx.append((k + 1, 100 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) else 0.0))
    avg = sum(v for _, v in dx[:period]) / period
    out[dx[period - 1][0]] = avg
    for i, v in dx[period:]:
        avg = (avg * (period - 1) + v) / period
        out[i] = avg
    return out
