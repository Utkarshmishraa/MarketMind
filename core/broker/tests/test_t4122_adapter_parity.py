"""T-4122: the server's numpy/pandas adapter (wilder_indicators.py) holds no maths of its own: every function equals the
shared/contracts/indicators.py result on fixed data with None read as NaN, edge cases included (empty, one value, shorter
than the period, exactly the period, a flat series, a NaN inside), and a pandas Series comes back on its own index.
SIMULATED data only."""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.services import wilder_indicators as wi  # noqa: E402
from shared.contracts import indicators as MI  # noqa: E402

NAN = float("nan")
P = 3


def _walk(n, seed=3):
    rnd, p, out = random.Random(seed), 1500.0, []
    for _ in range(n):
        p += rnd.uniform(-9, 9)
        out.append(p)
    return out


CLOSES = {
    "empty": [], "one": [5.0], "short": [1.0, 2.0], "exact": [1.0, 2.0, 3.0], "flat": [7.0] * 30,
    "walk": _walk(260), "nan_inside": [1.0, 2.0, 3.0, NAN, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0],
}


def _hlc(c):
    rnd = random.Random(len(c))
    return [x + rnd.uniform(0, 4) for x in c], [x - rnd.uniform(0, 4) for x in c], list(c)


def _as_nan(values):
    return [NAN if v is None else float(v) for v in values]


def _same(got, want) -> bool:
    got = list(np.asarray(got, dtype=float))
    want = _as_nan(want)
    return len(got) == len(want) and all(g == w or (math.isnan(g) and math.isnan(w)) for g, w in zip(got, want))


@pytest.mark.parametrize("name", list(CLOSES))
def test_every_adapter_function_is_the_shared_result(name):
    c = CLOSES[name]
    h, l, cl = _hlc(c)
    assert _same(wi.sma(c, P), MI.sma(c, P))
    assert _same(wi.ema(c, P), MI.ema(c, P))
    assert _same(wi.rsi(c, P), MI.rsi(c, P))
    assert _same(wi.true_range(h, l, cl), MI.true_range(h, l, cl))
    assert _same(wi.atr(h, l, cl, P), MI.atr(h, l, cl, P))
    assert _same(wi.adx(h, l, cl, P), MI.adx(h, l, cl, P))
    for got, want in zip(wi.macd(c, 3, 5, 2), MI.macd(c, 3, 5, 2)):
        assert _same(got, want)
    for got, want in zip(wi.bollinger(c, P, 2.0), MI.bollinger(c, P, 2.0)):
        assert _same(got, want)
    line, direction = wi.supertrend(h, l, cl, P, 2.0)
    s_line, s_dir, _ = MI.supertrend(h, l, cl, P, 2.0)
    assert _same(line, s_line) and _same(direction, s_dir)


def test_a_pandas_series_comes_back_on_its_index_and_numpy_otherwise():
    c = CLOSES["walk"]
    idx = pd.date_range("2026-01-01", periods=len(c), freq="D")
    s = pd.Series(c, index=idx)
    out = wi.ema(s, 21)
    assert isinstance(out, pd.Series) and out.index.equals(idx)
    assert _same(out.to_numpy(), MI.ema(c, 21))
    assert isinstance(wi.ema(np.asarray(c), 21), np.ndarray)


def test_session_vwap_of_chart_candles_is_the_shared_session_vwap():
    c = CLOSES["walk"][:30]
    h, l, cl = _hlc(c)
    t0 = 1767225600 + 3 * 3600 + 45 * 60   # 1 Jan 2026 09:15 IST
    times = [t0 + 300 * i for i in range(15)] + [t0 + 86400 + 300 * i for i in range(15)]
    vols = [0.0] * 3 + [float(100 + i) for i in range(27)]
    candles = [{"time": t, "high": a, "low": b, "close": x, "volume": v} for t, a, b, x, v in zip(times, h, l, cl, vols)]
    sessions = [0] * 15 + [1] * 15
    assert _same(wi.session_vwap(candles), MI.session_vwap(h, l, cl, vols, sessions))
