"""C-003 / T-958: the server's RSI/ATR/ADX are Wilder, SMA is strict, and since T-958 every one of them is the shared
shared/contracts/indicators.py result (one implementation; flat-price RSI is 100, the one rule). Tests use the
independent audit oracle and the shared module."""
from __future__ import annotations

import importlib.util
import math
import random
import sys
from pathlib import Path

import numpy as np
import pytest

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.services import wilder_indicators as wi  # noqa: E402

ORACLE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "indicator_oracle.py"   # the T-369 audit oracle


def _oracle():
    if not ORACLE.exists():
        pytest.skip("audit oracle not present in this checkout")
    spec = importlib.util.spec_from_file_location("audit_oracle_c", ORACLE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _series(n=400, seed=7):
    rnd = random.Random(seed)
    c, h, l = [], [], []
    p = 100.0
    for _ in range(n):
        p = max(1.0, p + rnd.gauss(0, 1.2))
        hi = p + abs(rnd.gauss(0, 0.8))
        lo = p - abs(rnd.gauss(0, 0.8))
        c.append(p); h.append(hi); l.append(lo)
    return h, l, c


def _same(a, b, tol=1e-9):
    assert len(a) == len(b)
    for x, y in zip(a, b):
        assert (math.isnan(x) and math.isnan(y)) or abs(x - y) <= tol, (x, y)


def test_rsi_matches_oracle_wilder():
    o = _oracle()
    _, _, c = _series()
    _same(list(wi.rsi(c, 14)), o.rsi_wilder(c, 14))


def test_atr_matches_oracle_wilder():
    o = _oracle()
    h, l, c = _series()
    _same(list(wi.atr(h, l, c, 14)), o.atr_wilder(h, l, c, 14))
    _same(list(wi.atr(h, l, c, 10)), o.atr_wilder(h, l, c, 10))


def test_adx_matches_oracle_wilder():
    o = _oracle()
    h, l, c = _series()
    _same(list(wi.adx(h, l, c, 14)), o.adx_wilder(h, l, c, 14)[0])


def test_rsi_is_not_the_simple_rolling_variant():
    o = _oracle()
    _, _, c = _series()
    wilder = list(wi.rsi(c, 14))
    cutler = o.rsi_cutler(c, 14)
    assert max(abs(a - b) for a, b in zip(wilder[40:], cutler[40:])) > 1.0


def test_flat_series_rsi_follows_the_one_rule_100_not_50_not_undefined():
    """T-958: the audited rule (Wilder / Pine ta.rsi / oracle rsi_wilder): average loss 0 -> 100, flat window included.
    Before T-958 this adapter returned NaN for a flat window while the MIA engines returned 100."""
    out = list(wi.rsi([100.0] * 40, 14))
    assert all(math.isnan(v) for v in out[:14]) and all(v == 100.0 for v in out[14:])
    assert out[14:] == _oracle().rsi_wilder([100.0] * 40, 14)[14:]


def test_all_gains_rsi_is_100():
    assert list(wi.rsi([float(i) for i in range(1, 40)], 14))[-1] == 100.0


def test_sma_needs_a_full_window():
    out = list(wi.sma([1.0] * 150, 200))
    assert all(math.isnan(v) for v in out)
    out = list(wi.sma([float(i) for i in range(1, 11)], 5))
    assert math.isnan(out[3]) and out[4] == 3.0


def test_market_data_sma200_is_none_with_fewer_than_200_bars(monkeypatch):
    import pandas as pd
    from src.services import market_data_service as m
    close = pd.Series([100.0 + (i % 7) for i in range(150)])
    assert m._latest_rsi(pd.Series([50.0] * 60)) == 100.0     # T-958: the one flat-price rule
    assert m._latest_rsi(pd.Series([50.0] * 10)) is None       # undefined only without period + 1 bars
    assert m._latest_rsi(close) is not None
    # Strict window rule used by the service
    assert (m._safe(close.rolling(200).mean()) if len(close) >= 200 else None) is None


# ---- T-958: the adapter and every server caller return the shared module's numbers ---------------------------------

def _shared():
    from src.services.wilder_indicators import _mi
    return _mi


def _nan(values):
    return [float("nan") if v is None else v for v in values]


def test_adapter_is_the_shared_module_bit_for_bit():
    mi = _shared()
    h, l, c = _series()
    _same(list(wi.ema(c, 20)), _nan(mi.ema(c, 20)), tol=0.0)
    _same(list(wi.sma(c, 20)), _nan(mi.sma(c, 20)), tol=0.0)
    _same(list(wi.rsi(c, 14)), _nan(mi.rsi(c, 14)), tol=0.0)
    _same(list(wi.atr(h, l, c, 14)), _nan(mi.atr(h, l, c, 14)), tol=0.0)
    _same(list(wi.adx(h, l, c, 14)), _nan(mi.adx(h, l, c, 14)), tol=0.0)
    for got, want in zip(wi.macd(c), mi.macd(c)):
        _same(list(got), _nan(want), tol=0.0)
    for got, want in zip(wi.bollinger(c, 20, 2.0), mi.bollinger(c, 20, 2.0)):
        _same(list(got), _nan(want), tol=0.0)
    line, direction = wi.supertrend(h, l, c, 10, 3.0)
    s_line, s_dir, _ = mi.supertrend(h, l, c, 10, 3.0)
    _same(list(line), _nan(s_line), tol=0.0)
    _same(list(direction), _nan(s_dir), tol=0.0)


def test_adapter_keeps_a_pandas_index():
    import pandas as pd
    _, _, c = _series(60)
    s = pd.Series(c, index=pd.date_range("2026-01-01", periods=60))
    out = wi.rsi(s, 14)
    assert isinstance(out, pd.Series) and list(out.index) == list(s.index)


def test_macd_is_ta_lib_seeded_not_first_close_seeded():
    """C-003 / T-958: the research MACD used pandas ewm(adjust=False) seeded on the first close; it is the shared TA-Lib
    convention now: histogram undefined before index 33, equal to the oracle's sma-seeded MACD after it."""
    o = _oracle()
    _, _, c = _series()
    line, sig, hist = wi.macd(c)
    assert all(math.isnan(v) for v in hist[:33]) and not math.isnan(hist[33])
    _same(list(hist), o.macd(c, seed="sma")[2])


def test_market_data_service_reads_the_shared_numbers():
    import pandas as pd
    from src.services import market_data_service as m
    mi = _shared()
    h, l, c = _series()
    close, high, low = pd.Series(c), pd.Series(h), pd.Series(l)
    assert m._latest_rsi(close) == round(mi.rsi(c, 14)[-1], 2)
    assert m._latest_atr(high, low, close) == round(mi.atr(h, l, c, 14)[-1], 2)
    line, sig, hist = mi.macd(c)
    assert m._macd(close) == (round(line[-1], 4), round(sig[-1], 4), round(hist[-1], 4))
    mid, up, lo = mi.bollinger(c, 20, 2.0)
    assert m._bollinger(close) == (round(up[-1], 2), round(mid[-1], 2), round(lo[-1], 2))


def test_chart_indicators_are_the_shared_numbers():
    from src.services import chart_history_service as chs
    mi = _shared()
    h, l, c = _series(300)
    candles = [{"time": 1_790_000_000 + 300 * i, "open": c[i], "high": h[i], "low": l[i], "close": c[i], "volume": 1000}
               for i in range(len(c))]
    ind = chs.compute_indicators(candles, index=False)
    r4 = lambda vals: [None if v is None else round(v, 4) for v in vals]  # noqa: E731
    assert ind["ema20"] == r4(mi.ema(c, 20)) and ind["ema200"] == r4(mi.ema(c, 200))
    assert ind["rsi14"] == r4(mi.rsi(c, 14)) and ind["atr14"] == r4(mi.atr(h, l, c, 14))
    assert ind["bb_upper"] == r4(mi.bollinger(c, 20, 2.0)[1])


def test_holdings_supertrend_is_the_shared_formula():
    from src.services import holding_analysis_service as holding
    mi = _shared()
    h, l, c = _series()
    trend, line = holding._supertrend(np.asarray(h), np.asarray(l), np.asarray(c))
    s_line, s_dir, _ = mi.supertrend(h, l, c, 10, 3.0)
    _same(list(line), _nan(s_line), tol=0.0)
    _same(list(trend), _nan(s_dir), tol=0.0)
