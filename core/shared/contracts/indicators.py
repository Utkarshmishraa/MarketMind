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
* DEMA(n): 2 x EMA(n) - EMA(EMA(n), n), the inner EMA over the outer's defined values; first value at index 2n-2.
* Oscillators (T-3253: moved from backtest/oscillators.py, deleted; the textbook definitions, hand-worked fixtures in
  backtest/tests/test_t3249_oscillator_rules.py): Stochastic(n, k, d) (George Lane; StockCharts ChartSchool "Stochastic
  Oscillator"): raw %K = 100 x (C - LL(n)) / (HH(n) - LL(n)), slow %K = SMA(k) of raw %K, %D = SMA(d) of slow %K; a flat
  window or an SMA window holding an undefined value has none. CCI(n) (Donald Lambert 1980; ChartSchool "Commodity Channel
  Index"): TP = (H+L+C)/3, (TP - SMA(TP, n)) / (0.015 x mean absolute deviation); none when the deviation is 0. Williams
  %R(n) (Larry Williams; ChartSchool "Williams %R"): -100 x (HH(n) - C) / (HH(n) - LL(n)); none on a flat window. DMI(n)
  (Wilder 1978): +DI / -DI = 100 x the Wilder-summed +DM / -DM over TR exactly as ``adx`` sums them; first value at index
  n, 0 when the TR sum is 0. Fisher(n) (Ehlers, TASC Nov 2002): the median price placed in its n-bar range,
  value = 0.66 x (place - 0.5) + 0.67 x previous clamped to +/-0.999, Fisher = 0.5 x ln((1+v)/(1-v)) + 0.5 x previous;
  first value at index n-1, a flat window places the price at 0.5.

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


def dema(values: Sequence[float], period: int) -> list[Optional[float]]:
    """DEMA(period) = 2 x EMA(period) - EMA(EMA(period), period); None until the inner average has warmed up
    (index 2 x period - 2). Built on the one EMA (T-3143: moved here from backtest.alert_filter)."""
    once = ema(values, period)
    out: list[Optional[float]] = [None] * len(values)
    first = next((i for i, v in enumerate(once) if v is not None), None)
    if first is None:
        return out
    for i, twice in enumerate(ema(once[first:], period), start=first):
        if twice is not None:
            out[i] = 2 * once[i] - twice
    return out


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


# --------------------------------------------------------------------------- oscillators (T-3249 / T-3291; moved here by T-3253)


def _window_mean(values: Sequence[Optional[float]], period: int) -> list[Optional[float]]:
    """Mean of the last ``period`` values; None while any value of the window is None (same sum order as ``sma``)."""
    period = _check(period)
    out: list[Optional[float]] = [None] * len(values)
    for i in range(period - 1, len(values)):
        s = 0.0
        for j in range(i - period + 1, i + 1):
            v = values[j]
            if v is None:
                break
            s += v
        else:
            out[i] = s / period
    return out


def _range(highs: Sequence[float], lows: Sequence[float], period: int) -> tuple[list[Optional[float]], list[Optional[float]]]:
    """(highest high, lowest low) of the last ``period`` bars; None before index period-1."""
    period = _check(period)
    hh: list[Optional[float]] = [None] * len(highs)
    ll: list[Optional[float]] = [None] * len(lows)
    for i in range(period - 1, len(highs)):
        hh[i] = max(highs[i - period + 1:i + 1])
        ll[i] = min(lows[i - period + 1:i + 1])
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
    period = _check(period)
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


def dmi(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14) -> tuple[list[Optional[float]], list[Optional[float]]]:
    """(+DI, -DI) of Wilder's DMI(period); first value at index period. The sums are ``adx``'s; ``adx`` stays the one ADX."""
    period = _check(period)
    n = len(closes)
    plus: list[Optional[float]] = [None] * n
    minus: list[Optional[float]] = [None] * n
    if n <= period:
        return plus, minus
    tr, pdm, mdm = [], [], []
    for i in range(1, n):
        up, dn = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    st, sp, sm = sum(tr[:period]), sum(pdm[:period]), sum(mdm[:period])
    for k in range(period - 1, len(tr)):
        if k > period - 1:
            st = st - st / period + tr[k]
            sp = sp - sp / period + pdm[k]
            sm = sm - sm / period + mdm[k]
        plus[k + 1] = 100 * sp / st if st else 0.0
        minus[k + 1] = 100 * sm / st if st else 0.0
    return plus, minus


def fisher(highs: Sequence[float], lows: Sequence[float], period: int = 10) -> list[Optional[float]]:
    """Ehlers' Fisher transform(period) of the median price; first value at index period-1."""
    hh, ll = _range(highs, lows, period)
    out: list[Optional[float]] = [None] * len(highs)
    value = fish = 0.0
    for i, (h, low) in enumerate(zip(hh, ll)):
        if h is None:
            continue
        mid = (highs[i] + lows[i]) / 2.0
        place = (mid - low) / (h - low) if h > low else 0.5
        value = max(-0.999, min(0.999, 0.33 * 2 * (place - 0.5) + 0.67 * value))
        fish = 0.5 * math.log((1 + value) / (1 - value)) + 0.5 * fish
        out[i] = fish
    return out


# --------------------------------------------------------------------------- channels and trend overlays (T-3231 published rules, 13 Nov 2026)


def donchian(highs: Sequence[float], lows: Sequence[float], period: int = 20) -> tuple[list[Optional[float]], list[Optional[float]]]:
    """(upper, lower) Donchian channel: highest high and lowest low of the last ``period`` bars INCLUDING the bar (Richard Donchian;
    the Turtle rules read the channel of the bars BEFORE the breakout bar: the caller shifts by one); first value at index period-1."""
    return _range(highs, lows, period)


def keltner(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], ema_period: int = 20, atr_period: int = 10,
            multiplier: float = 2.0) -> tuple[list[Optional[float]], list[Optional[float]], list[Optional[float]]]:
    """(middle, upper, lower) Keltner channel (StockCharts ChartSchool "Keltner Channels", Chester Keltner / Linda Raschke's ATR form):
    middle = EMA(ema_period) of the close, bands = middle +/- multiplier x ATR(atr_period); None until both are defined."""
    mid = ema(closes, ema_period)
    a = atr(highs, lows, closes, atr_period)
    up: list[Optional[float]] = [None] * len(closes)
    lo: list[Optional[float]] = [None] * len(closes)
    for i, (m, r) in enumerate(zip(mid, a)):
        if m is not None and r is not None:
            up[i], lo[i] = m + multiplier * r, m - multiplier * r
    return mid, up, lo


def heikin_ashi(opens: Sequence[float], highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]):
    """(open, high, low, close) Heikin-Ashi candles (Dan Valcu, TASC Feb 2004): close = (O+H+L+C)/4, open = (previous HA open +
    previous HA close)/2 seeded with (O+C)/2 of the first bar, high = max(H, HA open, HA close), low = min(L, HA open, HA close).
    Defined from the first bar (its open is the seed)."""
    n = len(closes)
    ho: list[float] = [0.0] * n
    hh: list[float] = [0.0] * n
    hl: list[float] = [0.0] * n
    hc: list[float] = [0.0] * n
    for i in range(n):
        hc[i] = (opens[i] + highs[i] + lows[i] + closes[i]) / 4.0
        ho[i] = (opens[0] + closes[0]) / 2.0 if i == 0 else (ho[i - 1] + hc[i - 1]) / 2.0
        hh[i] = max(highs[i], ho[i], hc[i])
        hl[i] = min(lows[i], ho[i], hc[i])
    return ho, hh, hl, hc


def parabolic_sar(highs: Sequence[float], lows: Sequence[float], step: float = 0.02,
                  max_step: float = 0.2) -> tuple[list[Optional[float]], list[Optional[int]]]:
    """(SAR, direction) of Wilder's Parabolic SAR (1978; StockCharts ChartSchool "Parabolic SAR", 0.02 / 0.20). ``sar[i]`` is the stop
    in force DURING bar i (computed from bars before it, so known before bar i trades); ``direction[i]`` the trend AFTER bar i (1 = long,
    -1 = short): a bar whose low (high) reaches its long (short) SAR reverses it. Start: bar 1 is long when its high is at or above bar
    0's high (else short), its SAR bar 0's low (high), the extreme point (EP) bar 0's high (low). After a bar that does not reverse: the
    EP and the acceleration factor (AF, +``step`` per new extreme, at most ``max_step``) take the bar's extreme, and the next SAR =
    SAR + AF x (EP - SAR), held no higher (lower) than the lows (highs) of this bar and the one before. After a reversal: the next SAR is
    the old trend's EP, the EP the bar's extreme, AF back to ``step``. Bar 0 has none."""
    n = len(highs)
    sar: list[Optional[float]] = [None] * n
    direction: list[Optional[int]] = [None] * n
    if n < 2:
        return sar, direction
    d = 1 if highs[1] >= highs[0] else -1
    s = lows[0] if d == 1 else highs[0]
    ep = highs[0] if d == 1 else lows[0]
    af = step
    for i in range(1, n):
        sar[i] = s
        if d == 1 and lows[i] <= s:
            d, s, ep, af = -1, ep, lows[i], step
        elif d == -1 and highs[i] >= s:
            d, s, ep, af = 1, ep, highs[i], step
        else:
            if d == 1 and highs[i] > ep:
                ep, af = highs[i], min(af + step, max_step)
            elif d == -1 and lows[i] < ep:
                ep, af = lows[i], min(af + step, max_step)
            s = s + af * (ep - s)
            s = min(s, lows[i], lows[i - 1]) if d == 1 else max(s, highs[i], highs[i - 1])
        direction[i] = d
    return sar, direction


def ichimoku(highs: Sequence[float], lows: Sequence[float], tenkan: int = 9, kijun: int = 26, senkou_b: int = 52):
    """(tenkan, kijun, span_a, span_b) of Ichimoku Kinko Hyo (Goichi Hosoda; StockCharts ChartSchool "Ichimoku Cloud", 9 / 26 / 52):
    tenkan / kijun = the midpoint of the highest high and lowest low of the last 9 / 26 bars, span A = (tenkan + kijun) / 2, span B =
    the 52-bar midpoint. Spans are returned UNSHIFTED (as computed at bar i); the chart plots them ``kijun`` bars ahead, so the cloud
    under bar i is span[i - kijun] (the caller shifts)."""
    def mid(period: int) -> list[Optional[float]]:
        hh, ll = _range(highs, lows, period)
        return [None if h is None else (h + low) / 2.0 for h, low in zip(hh, ll)]
    t, k, b = mid(tenkan), mid(kijun), mid(senkou_b)
    a = [None if x is None or y is None else (x + y) / 2.0 for x, y in zip(t, k)]
    return t, k, a, b
