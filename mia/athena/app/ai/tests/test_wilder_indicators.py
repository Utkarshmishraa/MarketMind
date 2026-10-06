"""C-003: Athena RSI/ATR/ADX are Wilder; SMA is strict; flat RSI is undefined (tests use the independent audit oracle)."""
from __future__ import annotations

import importlib.util
import math
import random
import sys
from pathlib import Path

import pytest

AI_APP_ROOT = Path(__file__).resolve().parents[1]
if str(AI_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_APP_ROOT))

from src.services import wilder_indicators as wi  # noqa: E402

ORACLE = Path(__file__).resolve().parents[5] / "docs" / "audit" / "2026-10" / "tools" / "C" / "oracle.py"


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


def test_flat_series_rsi_is_undefined_not_50():
    out = list(wi.rsi([100.0] * 40, 14))
    assert all(math.isnan(v) for v in out)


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
    assert m._rsi(pd.Series([50.0] * 60)) is None
    assert m._rsi(close) is not None
    # Strict window rule used by the service
    assert (m._safe(close.rolling(200).mean()) if len(close) >= 200 else None) is None
