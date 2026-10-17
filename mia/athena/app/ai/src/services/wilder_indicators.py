"""Standard (Wilder 1978) RSI / ATR / ADX and a strict SMA for Athena (C-003, 6 Oct 2026).

Definitions (verified against the independent oracle docs/audit/2026-10/tools/C/oracle.py):
- RSI: Wilder smoothing (alpha 1/n) seeded with the SMA of the first n gains/losses; first value at index n;
  100 when the average loss is 0 and the average gain is > 0; undefined (NaN) for a flat window (0/0).
- ATR: Wilder RMA of the true range, seeded with the SMA of the first n true ranges (TR[0] = high - low).
- ADX: Wilder summed smoothing of TR/+DM/-DM, DX averaged over the first n values, then Wilder-smoothed.
- SMA: NaN until a full window exists (never a shorter window).
Pure numpy; returns pandas Series aligned to the input index when given a Series, else numpy arrays.
"""
from __future__ import annotations

import numpy as np


def _arr(x) -> np.ndarray:
    return np.asarray(x, dtype=float)


def _wrap(like, out: np.ndarray):
    try:
        import pandas as pd
        if isinstance(like, pd.Series):
            return pd.Series(out, index=like.index)
    except Exception:  # pragma: no cover
        pass
    return out


def sma(values, period: int):
    x = _arr(values)
    out = np.full(len(x), np.nan)
    for i in range(period - 1, len(x)):
        out[i] = float(np.mean(x[i - period + 1:i + 1]))
    return _wrap(values, out)


def rsi(close, period: int = 14):
    c = _arr(close)
    out = np.full(len(c), np.nan)
    if len(c) <= period:
        return _wrap(close, out)
    d = np.diff(c)
    g = np.where(d > 0, d, 0.0)
    s = np.where(d < 0, -d, 0.0)
    ag, al = float(np.mean(g[:period])), float(np.mean(s[:period]))

    def val(ag, al):
        if al == 0:
            return np.nan if ag == 0 else 100.0
        return 100.0 - 100.0 / (1.0 + ag / al)

    out[period] = val(ag, al)
    for i in range(period + 1, len(c)):
        ag = (ag * (period - 1) + g[i - 1]) / period
        al = (al * (period - 1) + s[i - 1]) / period
        out[i] = val(ag, al)
    return _wrap(close, out)


def true_range(high, low, close) -> np.ndarray:
    h, l, c = _arr(high), _arr(low), _arr(close)
    tr = np.empty(len(c))
    if len(c):
        tr[0] = h[0] - l[0]
    for i in range(1, len(c)):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    return tr


def atr(high, low, close, period: int = 14):
    tr = true_range(high, low, close)
    out = np.full(len(tr), np.nan)
    if len(tr) < period:
        return _wrap(close, out)
    cur = float(np.mean(tr[:period]))
    out[period - 1] = cur
    for i in range(period, len(tr)):
        cur = (cur * (period - 1) + tr[i]) / period
        out[i] = cur
    return _wrap(close, out)


def supertrend(high, low, close, period: int = 7, multiplier: float = 3.0):
    """Supertrend (T-954), the same formula as the Orchestrator's orchestrator/indicators.py supertrend_series (T-875;
    Athena cannot import the Orchestrator, so this is a port held to the shared fixture
    mia/tests/fixtures/supertrend_parity.json): Wilder ATR (above); bands hl2 +/- multiplier x ATR seeded at bar
    period-1; the upper band only narrows while the previous close stays at or under it and the lower band only rises
    while the previous close stays at or above it (otherwise each RESETS to its basic band); the direction flips when
    the close crosses the CURRENT final band. Returns (line, direction) numpy arrays, NaN before bar 2 x period;
    direction 1 = line under price (bullish), -1 = line over price."""
    h, l, c = _arr(high), _arr(low), _arr(close)
    n = len(c)
    line, direction = np.full(n, np.nan), np.full(n, np.nan)
    first, valid = period - 1, period * 2
    if n <= valid:
        return line, direction
    a = atr(h, l, c, period)
    hl2 = (h + l) / 2.0
    fu, fl = hl2[first] + multiplier * a[first], hl2[first] - multiplier * a[first]
    d = 1 if c[first] >= fl else -1
    for i in range(first + 1, n):
        bu, bl = hl2[i] + multiplier * a[i], hl2[i] - multiplier * a[i]
        prev_close = c[i - 1]
        fu, fl = (min(bu, fu) if prev_close <= fu else bu), (max(bl, fl) if prev_close >= fl else bl)
        if d == -1 and c[i] > fu:
            d = 1
        elif d == 1 and c[i] < fl:
            d = -1
        if i >= valid:
            line[i], direction[i] = (fl if d == 1 else fu), d
    return line, direction


def adx(high, low, close, period: int = 14):
    """Returns the ADX series (NaN until 2*period bars exist)."""
    h, l, c = _arr(high), _arr(low), _arr(close)
    n = len(c)
    out = np.full(n, np.nan)
    if n < 2 * period + 1:
        return _wrap(close, out)
    tr, pdm, mdm = [], [], []
    for i in range(1, n):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
        tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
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
    a = sum(v for _, v in dx[:period]) / period
    out[dx[period - 1][0]] = a
    for i, v in dx[period:]:
        a = (a * (period - 1) + v) / period
        out[i] = a
    return _wrap(close, out)
