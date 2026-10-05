"""Indicator maths for the signal engine (T-242, requirement R-084).

Three equivalent implementations of EMA, SMA, Wilder RSI and Wilder ATR:

1. Numba CPU JIT kernels (lazy import, ``cache=False``, no ``parallel``, never any GPU target).
2. Pure-Python reference functions (``*_ref``): the always-available fallback and the test oracle.
3. A streaming :class:`IndicatorSeries` using the same recurrences, O(1) per bar.

Conventions (identical to ``orchestrator/indicators.py``):
* EMA seeded by the simple mean of the first ``period`` values, then ``a*x + (1-a)*prev`` with ``a = 2/(p+1)``.
* RSI/ATR: Wilder smoothing seeded by the simple mean of the first ``period`` gains/losses (or true ranges).
  First true range is ``high - low``. RSI is 100.0 when the average loss is zero.
* Values are ``None`` until seeded, never 0.
* The volume MA used by the rules is the SMA of the ``vol_ma`` bars BEFORE the current bar.

The Python implementations and the streaming form are bit-for-bit identical (same operation order). Numba output is
checked against them to 1e-9 (LLVM may legally differ in the last ulp).
"""
from __future__ import annotations

import math
import os
from collections import deque
from typing import Optional, Sequence

from .types import Bar, Snapshot

_NAN = float("nan")

# --------------------------------------------------------------------------- reference (pure Python)


def sum_seq(values: Sequence[float]) -> float:
    s = 0.0
    for v in values:
        s += v
    return s


def sma_ref(values: Sequence[float], period: int) -> list[float]:
    """Plain SMA, NaN until ``period`` values exist. Each window is summed oldest-first (no rolling drift)."""
    n = len(values)
    out = [_NAN] * n
    for i in range(period - 1, n):
        s = 0.0
        for j in range(i - period + 1, i + 1):
            s += values[j]
        out[i] = s / period
    return out


def ema_ref(values: Sequence[float], period: int) -> list[float]:
    n = len(values)
    out = [_NAN] * n
    if period < 1 or n < period:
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


def _rsi_value(ag: float, al: float) -> float:
    if al == 0.0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + ag / al)


def rsi_core_ref(closes: Sequence[float], period: int):
    """Returns (rsi list with NaN, final avg_gain, final avg_loss); averages NaN when not seeded."""
    n = len(closes)
    out = [_NAN] * n
    if period < 1 or n <= period:
        return out, _NAN, _NAN
    sg = 0.0
    sl = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        sg += d if d > 0.0 else 0.0
        sl += -d if d < 0.0 else 0.0
    ag = sg / period
    al = sl / period
    out[period] = _rsi_value(ag, al)
    for i in range(period + 1, n):
        d = closes[i] - closes[i - 1]
        g = d if d > 0.0 else 0.0
        l_ = -d if d < 0.0 else 0.0
        ag = (ag * (period - 1) + g) / period
        al = (al * (period - 1) + l_) / period
        out[i] = _rsi_value(ag, al)
    return out, ag, al


def rsi_ref(closes: Sequence[float], period: int = 14) -> list[float]:
    return rsi_core_ref(closes, period)[0]


def _tr(h: float, l_: float, pc: float) -> float:
    m = h - l_
    b = abs(h - pc)
    c = abs(l_ - pc)
    if b > m:
        m = b
    if c > m:
        m = c
    return m


def atr_ref(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14) -> list[float]:
    n = len(closes)
    out = [_NAN] * n
    if period < 1 or n < period:
        return out
    s = 0.0
    for i in range(period):
        s += (highs[i] - lows[i]) if i == 0 else _tr(highs[i], lows[i], closes[i - 1])
    cur = s / period
    out[period - 1] = cur
    for i in range(period, n):
        cur = (cur * (period - 1) + _tr(highs[i], lows[i], closes[i - 1])) / period
        out[i] = cur
    return out


# --------------------------------------------------------------------------- Numba kernels (lazy, CPU only)

_KERNELS: Optional[dict] = None
_KERNELS_TRIED = False
_BACKEND = os.environ.get("MIA_SIGNAL_INDICATOR_BACKEND", "auto").strip().lower() or "auto"
if _BACKEND not in ("auto", "python", "numba"):
    _BACKEND = "auto"


def _load_kernels() -> Optional[dict]:
    """Import numba lazily and build the kernels once. Returns None when numba/numpy is unavailable.

    Only CPU ``njit`` is used: no GPU target, no multi-threaded loops, ``cache=False`` (the service user's __pycache__ may
    be read-only). Any failure (missing package, incompatible numpy, LLVM error) degrades to the Python path.
    """
    global _KERNELS, _KERNELS_TRIED
    if _KERNELS_TRIED:
        return _KERNELS
    _KERNELS_TRIED = True
    try:
        import numpy as np
        from numba import njit  # lazy on purpose
    except Exception:  # any import problem means "fall back"
        return None
    try:
        jit = njit(cache=False, nogil=True)

        @jit
        def sma_nb(values, period):
            n = values.shape[0]
            out = np.full(n, np.nan)
            for i in range(period - 1, n):
                s = 0.0
                for j in range(i - period + 1, i + 1):
                    s += values[j]
                out[i] = s / period
            return out

        @jit
        def ema_nb(values, period):
            n = values.shape[0]
            out = np.full(n, np.nan)
            if period < 1 or n < period:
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

        @jit
        def rsi_nb(closes, period):
            n = closes.shape[0]
            out = np.full(n, np.nan)
            if period < 1 or n <= period:
                return out, np.nan, np.nan
            sg = 0.0
            sl = 0.0
            for i in range(1, period + 1):
                d = closes[i] - closes[i - 1]
                sg += d if d > 0.0 else 0.0
                sl += -d if d < 0.0 else 0.0
            ag = sg / period
            al = sl / period
            out[period] = 100.0 if al == 0.0 else 100.0 - 100.0 / (1.0 + ag / al)
            for i in range(period + 1, n):
                d = closes[i] - closes[i - 1]
                g = d if d > 0.0 else 0.0
                l_ = -d if d < 0.0 else 0.0
                ag = (ag * (period - 1) + g) / period
                al = (al * (period - 1) + l_) / period
                out[i] = 100.0 if al == 0.0 else 100.0 - 100.0 / (1.0 + ag / al)
            return out, ag, al

        @jit
        def atr_nb(highs, lows, closes, period):
            n = closes.shape[0]
            out = np.full(n, np.nan)
            if period < 1 or n < period:
                return out
            s = 0.0
            for i in range(period):
                if i == 0:
                    s += highs[0] - lows[0]
                else:
                    pc = closes[i - 1]
                    s += max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc))
            cur = s / period
            out[period - 1] = cur
            for i in range(period, n):
                pc = closes[i - 1]
                tr = max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc))
                cur = (cur * (period - 1) + tr) / period
                out[i] = cur
            return out

        # compile now so an LLVM problem surfaces here (and falls back) instead of mid-session
        probe = np.arange(1.0, 40.0)
        sma_nb(probe, 3)
        ema_nb(probe, 3)
        rsi_nb(probe, 3)
        atr_nb(probe + 1.0, probe, probe, 3)
        _KERNELS = {"np": np, "sma": sma_nb, "ema": ema_nb, "rsi": rsi_nb, "atr": atr_nb}
    except Exception:
        _KERNELS = None
    return _KERNELS


def set_backend(name: str) -> None:
    """``auto`` (numba when importable, else Python), ``python`` (force the fallback) or ``numba`` (error if missing)."""
    global _BACKEND
    if name not in ("auto", "python", "numba"):
        raise ValueError("backend must be auto|python|numba")
    _BACKEND = name


def have_numba() -> bool:
    return _load_kernels() is not None


def active_implementation() -> str:
    """'numba' or 'python': what the batch functions use right now (report it in /health)."""
    if _BACKEND == "python":
        return "python"
    if _load_kernels() is not None:
        return "numba"
    if _BACKEND == "numba":
        raise RuntimeError("numba backend requested but numba is not available")
    return "python"


def _nb() -> Optional[dict]:
    return _load_kernels() if active_implementation() == "numba" else None


def _clean(seq) -> list[Optional[float]]:
    return [None if (x != x) else float(x) for x in seq]


# --------------------------------------------------------------------------- public batch API


def sma(values: Sequence[float], period: int) -> list[Optional[float]]:
    k = _nb()
    if k is None:
        return _clean(sma_ref(values, period))
    return _clean(k["sma"](k["np"].asarray(values, dtype=float), int(period)).tolist())


def ema(values: Sequence[float], period: int) -> list[Optional[float]]:
    k = _nb()
    if k is None:
        return _clean(ema_ref(values, period))
    return _clean(k["ema"](k["np"].asarray(values, dtype=float), int(period)).tolist())


def _rsi_core(closes: Sequence[float], period: int):
    k = _nb()
    if k is None:
        return rsi_core_ref(closes, period)
    out, ag, al = k["rsi"](k["np"].asarray(closes, dtype=float), int(period))
    return out.tolist(), float(ag), float(al)


def rsi_wilder(closes: Sequence[float], period: int = 14) -> list[Optional[float]]:
    return _clean(_rsi_core(closes, period)[0])


def atr_wilder(h: Sequence[float], l: Sequence[float], c: Sequence[float], period: int = 14) -> list[Optional[float]]:  # noqa: E741
    k = _nb()
    if k is None:
        return _clean(atr_ref(h, l, c, period))
    np = k["np"]
    out = k["atr"](np.asarray(h, dtype=float), np.asarray(l, dtype=float), np.asarray(c, dtype=float), int(period))
    return _clean(out.tolist())


# --------------------------------------------------------------------------- streaming form

_EMA_FIELDS = {9: "ema9", 21: "ema21", 44: "ema44", 200: "ema200"}


class IndicatorSeries:
    """Per symbol x timeframe incremental indicators; ``push(bar)`` returns the Snapshot of that CLOSED bar.

    ``ema_periods`` may be a subset of (9, 21, 44, 200): unconfigured EMAs are reported as None (a 60m series only
    needs RSI, a 15m series only the EMA200). ``warm`` becomes true once ``warm_multiple * max(period)`` bars exist,
    the max taken over the configured periods only.
    """

    def __init__(self, tf: str, ema_periods: Sequence[int] = (9, 21, 44, 200), rsi: int = 14, atr: int = 14,
                 vol_ma: int = 20, warm_multiple: int = 3, keep: int = 64) -> None:
        for p in ema_periods:
            if p not in _EMA_FIELDS:
                raise ValueError(f"unsupported EMA period {p}; Snapshot carries {sorted(_EMA_FIELDS)}")
        self.tf = tf
        self.ema_periods = tuple(ema_periods)
        self.rsi_p, self.atr_p, self.vol_p = int(rsi), int(atr), int(vol_ma)
        self.warm_multiple = int(warm_multiple)
        self.warm_bars = self.warm_multiple * max((*self.ema_periods, self.rsi_p, self.atr_p, self.vol_p))
        self.keep = max(int(keep), 2)
        self.reset()

    def reset(self) -> None:
        self.n = 0
        self._snaps: deque = deque(maxlen=self.keep)
        self._ema: dict = {p: None for p in self.ema_periods}
        self._ema_sum: dict = {p: 0.0 for p in self.ema_periods}
        self._prev_close: Optional[float] = None
        self._ag: Optional[float] = None
        self._al: Optional[float] = None
        self._rsi_sg = 0.0
        self._rsi_sl = 0.0
        self._atr: Optional[float] = None
        self._atr_sum = 0.0
        self._vols: deque = deque(maxlen=self.vol_p)

    def seed(self, bars: Sequence[Bar]) -> None:
        """Rebuild from history with the batch kernels (fast); streaming state is left ready for ``push``."""
        self.reset()
        n = len(bars)
        if n == 0:
            return
        closes = [b.c for b in bars]
        highs = [b.h for b in bars]
        lows = [b.l for b in bars]
        vols = [float(b.v) for b in bars]
        ema_cols = {p: ema(closes, p) for p in self.ema_periods}
        rsi_raw, ag, al = _rsi_core(closes, self.rsi_p)
        rsi_vals = _clean(rsi_raw)
        atr_vals = atr_wilder(highs, lows, closes, self.atr_p)
        self.n = n
        for p in self.ema_periods:
            self._ema[p] = ema_cols[p][-1]
            if self._ema[p] is None:
                self._ema_sum[p] = sum_seq(closes)  # n < p here: still accumulating the seed
        self._prev_close = closes[-1]
        if n > self.rsi_p:
            self._ag, self._al = ag, al
        else:
            sg = sl = 0.0
            for i in range(1, n):
                d = closes[i] - closes[i - 1]
                sg += d if d > 0.0 else 0.0
                sl += -d if d < 0.0 else 0.0
            self._rsi_sg, self._rsi_sl = sg, sl
        self._atr = atr_vals[-1]
        if self._atr is None:
            s = 0.0
            for i in range(n):
                s += (highs[i] - lows[i]) if i == 0 else _tr(highs[i], lows[i], closes[i - 1])
            self._atr_sum = s
        for v in vols[-self.vol_p:]:
            self._vols.append(v)
        first = max(0, n - self.keep)
        for i in range(first, n):
            b = bars[i]
            vol_prev: Optional[float] = None
            if i >= self.vol_p:
                s = 0.0
                for j in range(i - self.vol_p, i):
                    s += vols[j]
                vol_prev = s / self.vol_p
            cols = {_EMA_FIELDS[p]: ema_cols[p][i] for p in self.ema_periods}
            self._snaps.append(Snapshot(
                ts_open=b.ts_open, close=b.c,
                ema9=cols.get("ema9"), ema21=cols.get("ema21"), ema44=cols.get("ema44"), ema200=cols.get("ema200"),
                rsi14=rsi_vals[i], atr14=atr_vals[i], vol_ma20_prev=vol_prev, warm=(i + 1) >= self.warm_bars))

    def push(self, bar: Bar) -> Snapshot:
        for x in (bar.o, bar.h, bar.l, bar.c):
            if not math.isfinite(x):
                raise ValueError("non-finite price in bar")
        c = bar.c
        vol_prev: Optional[float] = None
        if len(self._vols) == self.vol_p:
            s = 0.0
            for v in self._vols:
                s += v
            vol_prev = s / self.vol_p
        self._vols.append(float(bar.v))
        cols: dict = {}
        for p in self.ema_periods:
            cur = self._ema[p]
            if cur is None:
                self._ema_sum[p] += c
                if self.n + 1 == p:
                    cur = self._ema_sum[p] / p
            else:
                alpha = 2.0 / (p + 1)
                cur = alpha * c + (1.0 - alpha) * cur
            self._ema[p] = cur
            cols[_EMA_FIELDS[p]] = cur
        rsi_v: Optional[float] = None
        if self._prev_close is not None:
            d = c - self._prev_close
            g = d if d > 0.0 else 0.0
            l_ = -d if d < 0.0 else 0.0
            if self._ag is None:
                self._rsi_sg += g
                self._rsi_sl += l_
                if self.n == self.rsi_p:  # self.n = bars before this one: rsi_p deltas exist now
                    self._ag = self._rsi_sg / self.rsi_p
                    self._al = self._rsi_sl / self.rsi_p
                    rsi_v = _rsi_value(self._ag, self._al)
            else:
                self._ag = (self._ag * (self.rsi_p - 1) + g) / self.rsi_p
                self._al = (self._al * (self.rsi_p - 1) + l_) / self.rsi_p
                rsi_v = _rsi_value(self._ag, self._al)
        tr = (bar.h - bar.l) if self._prev_close is None else _tr(bar.h, bar.l, self._prev_close)
        if self._atr is None:
            self._atr_sum += tr
            if self.n + 1 == self.atr_p:
                self._atr = self._atr_sum / self.atr_p
        else:
            self._atr = (self._atr * (self.atr_p - 1) + tr) / self.atr_p
        self._prev_close = c
        self.n += 1
        snap = Snapshot(
            ts_open=bar.ts_open, close=c,
            ema9=cols.get("ema9"), ema21=cols.get("ema21"), ema44=cols.get("ema44"), ema200=cols.get("ema200"),
            rsi14=rsi_v, atr14=self._atr, vol_ma20_prev=vol_prev, warm=self.n >= self.warm_bars)
        self._snaps.append(snap)
        return snap

    def snapshots(self, n: int) -> tuple[Snapshot, ...]:
        """The last ``n`` snapshots, oldest first (fewer if less history is held)."""
        if n <= 0:
            return ()
        return tuple(list(self._snaps)[-n:])
