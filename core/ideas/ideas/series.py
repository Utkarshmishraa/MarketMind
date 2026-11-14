"""Indicator series over plain float lists. Each output index uses only inputs up to that index."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from itertools import islice

from ideas.clock import IST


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


# T-2917: a Bar holds only plain values (an aware datetime, floats / ints), so it can never be part of a reference cycle,
# yet as an instance of a slots class CPython's collector tracks it and every full collection walks it. The ideas bar
# cache keeps ~420k of them by the close (5 Nov after-close copy of the day's store: 1,157 series, 420k bars; the 4 Nov
# replay: 76 % of all tracked objects), so each full collection walked them all again, the T-2677 freezes were spent on
# them (24 cap reached by 12:00 on 5 Nov) and later full collections took >100 ms again. CPython untracks an exact tuple
# of plain values by itself; a Bar is told the same through the public C API ``PyObject_GC_UnTrack`` (safe on an
# untracked object; a dealloc untracks again). Reference counting still frees a bar the moment its last reference goes;
# only the collector's walk skips it. Applied only when every field is a plain value (``_PLAIN``), so no reference a
# collector would need is ever hidden. Any trouble (another interpreter): nothing is untracked, exactly as before.
_PLAIN = frozenset({datetime, float, int})


def _untrack_fn():
    try:
        import ctypes
        import gc
        fn = ctypes.pythonapi.PyObject_GC_UnTrack
        fn.argtypes, fn.restype = (ctypes.py_object,), None
        probe = Bar(datetime(2000, 1, 1, tzinfo=IST), 1.0, 1.0, 1.0, 1.0, 1)
        fn(probe)
        return fn if not gc.is_tracked(probe) else None
    except Exception:   # noqa: BLE001 - not CPython / no pythonapi: bars stay tracked, the old behaviour
        return None


_UNTRACK = _untrack_fn()


def untrack(bars) -> None:
    """T-2917: take long-lived bars (a cache's rows) out of the collector's walk; values and identity unchanged."""
    fn, plain = _UNTRACK, _PLAIN
    if fn is None:
        return
    for b in bars:
        if (type(b) is Bar and type(b.ts) in plain and type(b.open) in plain and type(b.high) in plain
                and type(b.low) in plain and type(b.close) in plain and type(b.volume) in plain):
            fn(b)


def bars_from_kite(rows: list[list], *, release: bool = False) -> list[Bar]:
    """Kite candle rows -> Bars sorted by time. ``release`` (T-3480, the backtest's 10-year series): the caller hands
    ``rows`` over; each row is dropped from the list once converted and equal numbers share one float object, so the
    peak is about the larger of rows and bars, not their sum. Values and order are the same either way."""
    import re as _re
    bars = []
    floats: dict[float, float] | None = {} if release else None
    for i, row in enumerate(rows):
        ts_str = _re.sub(r'([+-])(\d{2})(\d{2})$', r'\1\2:\3', str(row[0]))
        ts = datetime.fromisoformat(ts_str)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=IST)
        values = (float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]))
        if floats is not None:
            rows[i] = None
            # a zero is never shared: 0.0 and -0.0 are equal dict keys but print differently
            values = [floats.setdefault(v, v) if v else v for v in values]
        bars.append(Bar(ts, *values))
    if all(a.ts <= b.ts for a, b in zip(bars, islice(bars, 1, None))):
        return bars   # already in time order: sorted() would return the same order (it is stable)
    return sorted(bars, key=lambda bar: bar.ts)


# T-369 (audit C-004, C-006) / T-958: ONE convention and ONE implementation for every consumer of this module (ideas,
# backtest, selection regime, early exit): shared/contracts/indicators.py, the same maths collector.indicators and
# ideas.indicators use:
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
# The ideas modules import ema / rsi / wilder / macd from shared.contracts.indicators directly; only the two Bar-list
# adapters below live here.
from shared.contracts import indicators as _mi  # noqa: E402


def atr(bars: list[Bar], period: int = 14) -> list[float | None]:
    """Wilder ATR(period); None before index period-1."""
    return _mi.atr([b.high for b in bars], [b.low for b in bars], [b.close for b in bars], period)


def session_vwap(bars: list[Bar]) -> list[float | None]:
    """Cumulative VWAP that resets each IST session; None while volume is zero."""
    return _mi.session_vwap([b.high for b in bars], [b.low for b in bars], [b.close for b in bars],
                            [b.volume for b in bars], [b.session for b in bars])
