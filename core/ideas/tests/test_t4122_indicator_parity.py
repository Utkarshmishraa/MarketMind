"""T-4122: one indicator implementation (shared/contracts/indicators.py). Parity of every remaining copy with the shared
function on fixed data, edge cases included: empty, one value, shorter than the period, exactly the period, the period
plus one, a flat series, a NaN inside and a NaN first. The server's numpy/pandas adapter is held in
broker/tests/test_t4122_adapter_parity.py. SIMULATED data only."""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

import pytest

from shared.contracts import indicators as MI

NAN = float("nan")
T0 = datetime(2026, 9, 1, 3, 45, tzinfo=timezone.utc)
PERIOD = 3


def _walk(n: int, seed: int = 11) -> list[float]:
    rnd, p, out = random.Random(seed), 24000.0, []
    for _ in range(n):
        p += rnd.uniform(-12, 12)
        out.append(p)
    return out


CLOSES = {
    "empty": [],
    "one": [5.0],
    "short": [1.0, 2.0],
    "exact": [1.0, 2.0, 3.0],
    "exact_plus_one": [1.0, 2.0, 3.0, 2.5],
    "flat": [7.0] * 20,
    "walk": _walk(300),
    "nan_inside": [1.0, 2.0, 3.0, NAN, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0],
    "nan_first": [NAN] + [float(i) for i in range(1, 15)],
}
FINITE = [k for k in CLOSES if not k.startswith("nan")]


def _hlc(closes):
    rnd = random.Random(len(closes))
    highs = [c + rnd.uniform(0, 5) for c in closes]
    lows = [c - rnd.uniform(0, 5) for c in closes]
    return highs, lows, list(closes)


def _same(a, b) -> bool:
    """Equal bit for bit, a NaN equal to a NaN, None only equal to None."""
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x is None or y is None:
            if x is not y:
                return False
        elif not (x == y or (math.isnan(x) and math.isnan(y))):
            return False
    return True


# ---- the signal engine's batch functions (collector/indicators.py: accelerator over the shared module) --------------

@pytest.mark.parametrize("name", list(CLOSES))
def test_collector_python_path_is_the_shared_function(name):
    from collector import indicators as SE
    c = CLOSES[name]
    h, l, cl = _hlc(c)
    SE.set_backend("python")
    try:
        assert _same(SE.sma(c, PERIOD), MI.sma(c, PERIOD))
        assert _same(SE.ema(c, PERIOD), MI.ema(c, PERIOD))
        assert _same(SE.rsi_wilder(c, PERIOD), MI.rsi(c, PERIOD))
        assert _same(SE.atr_wilder(h, l, cl, PERIOD), MI.atr(h, l, cl, PERIOD))
    finally:
        SE.set_backend("auto")


@pytest.mark.parametrize("name", FINITE)
def test_collector_numba_path_equals_the_shared_function_on_finite_data(name):
    from collector import indicators as SE
    if not SE.have_numba():
        pytest.fail("numba is part of the collector image and the test environment")
    c = CLOSES[name]
    h, l, cl = _hlc(c)
    SE.set_backend("numba")
    try:
        for got, want in ((SE.sma(c, PERIOD), MI.sma(c, PERIOD)), (SE.ema(c, PERIOD), MI.ema(c, PERIOD)),
                          (SE.rsi_wilder(c, PERIOD), MI.rsi(c, PERIOD)),
                          (SE.atr_wilder(h, l, cl, PERIOD), MI.atr(h, l, cl, PERIOD))):
            assert [g is None for g in got] == [w is None for w in want]   # same warm-up
            assert all(abs(g - w) <= 1e-9 for g, w in zip(got, want) if w is not None)
    finally:
        SE.set_backend("auto")


def test_collector_numba_path_reports_none_where_the_shared_function_carries_nan():
    """The one known difference, kept (collector file, owner decision): numba's NaN output becomes None (``_clean``);
    the shared function and the Python path carry the NaN on. Bars are finite on the live path."""
    from collector import indicators as SE
    c = CLOSES["nan_inside"]
    SE.set_backend("numba")
    try:
        got = SE.ema(c, PERIOD)
    finally:
        SE.set_backend("auto")
    want = MI.ema(c, PERIOD)
    assert want[2] == got[2] == 2.0
    assert all(math.isnan(w) for w in want[3:]) and all(g is None for g in got[3:])


# ---- the AlphaTrend ATR of market_data/signals.py: the SMA of the shared true range ----------------------------------

def _old_alphatrend_atr(bars, n):
    """market_data.signals.atr_series as it stood before T-4122 (its own TR and window sum), kept as the parity oracle."""
    tr = []
    for i, (_, h, low, c) in enumerate(bars):
        tr.append(h - low if i == 0 else max(h - low, abs(h - bars[i - 1][3]), abs(low - bars[i - 1][3])))
    return [None if i < n - 1 else sum(tr[i - n + 1:i + 1]) / n for i in range(len(tr))]


@pytest.mark.parametrize("name", list(CLOSES))
@pytest.mark.parametrize("n", [1, PERIOD, 14])
def test_alphatrend_atr_is_the_shared_sma_of_the_true_range(name, n):
    from market_data import signals as sg
    h, l, c = _hlc(CLOSES[name])
    bars = [(T0 + timedelta(minutes=5 * i), hh, ll, cc) for i, (hh, ll, cc) in enumerate(zip(h, l, c))]
    old = _old_alphatrend_atr(bars, n)
    assert _same(sg.atr_series(bars, n), old)
    assert _same(MI.sma(MI.true_range(h, l, c), n), old)


# ---- the ideas engine's Bar adapters (ideas/ideas/series.py) ----------------------------------------------------------

@pytest.mark.parametrize("name", list(CLOSES))
def test_ideas_bar_adapters_are_the_shared_functions(name):
    from ideas.ideas import series
    from shared.contracts.bar import Bar
    h, l, c = _hlc(CLOSES[name])
    v = [float(100 + i) for i in range(len(c))]
    bars = [Bar(T0 + timedelta(minutes=5 * i), cc, hh, ll, cc, vv) for i, (hh, ll, cc, vv) in enumerate(zip(h, l, c, v))]
    assert _same(series.atr(bars, PERIOD), MI.atr(h, l, c, PERIOD))
    assert _same(series.session_vwap(bars), MI.session_vwap(h, l, c, v, [b.session for b in bars]))
