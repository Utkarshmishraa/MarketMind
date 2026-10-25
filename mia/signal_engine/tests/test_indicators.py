from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from fractions import Fraction

import pytest

from signal_engine import indicators as ind
from signal_engine.types import Bar

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 10, 1, 9, 15, tzinfo=IST)


def make_bars(n: int, seed: int = 7, start: float = 24000.0) -> list[Bar]:
    rnd = random.Random(seed)
    price = start
    out = []
    for i in range(n):
        o = price
        c = o + rnd.uniform(-30, 30)
        h = max(o, c) + rnd.uniform(0, 12)
        l = min(o, c) - rnd.uniform(0, 12)
        out.append(Bar("NIFTY", "5m", T0 + timedelta(minutes=5 * i), o, h, l, c, rnd.randint(500, 5000), "TICKS"))
        price = c
    return out


@pytest.fixture(autouse=True)
def _restore_backend():
    yield
    ind.set_backend("auto")


def python_only():
    ind.set_backend("python")


# --------------------------------------------------------------------------- hand-computed series

def test_ema_hand_computed_period3():
    python_only()
    assert ind.ema([1, 2, 3, 4, 5, 6], 3) == [None, None, 2.0, 3.0, 4.0, 5.0]


def test_sma_hand_computed():
    python_only()
    assert ind.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]


def test_rsi_hand_computed_period3():
    python_only()
    closes = [10, 11, 12, 11, 13, 12]
    ag, al = Fraction(2, 3), Fraction(1, 3)
    exp = [None, None, None, float(100 - 100 / (1 + ag / al))]
    for g, l_ in ((2, 0), (0, 1)):
        ag, al = (ag * 2 + g) / 3, (al * 2 + l_) / 3
        exp.append(float(100 - 100 / (1 + ag / al)))
    got = ind.rsi_wilder(closes, 3)
    assert got[:3] == [None, None, None]
    for g_, e in zip(got[3:], exp[3:]):
        assert g_ == pytest.approx(e, abs=1e-9)
    assert got[3] == pytest.approx(66.6666666667, abs=1e-9)


def test_rsi_all_gains_is_100_not_nan():
    python_only()
    assert ind.rsi_wilder(list(range(1, 30)), 14)[-1] == 100.0


def test_atr_hand_computed_period3():
    python_only()
    h = [11, 13, 13, 12.5]
    l = [9, 10.5, 11, 10]
    c = [10, 12, 12, 11]
    got = ind.atr_wilder(h, l, c, 3)
    assert got[:2] == [None, None]
    assert got[2] == pytest.approx(7 / 3, abs=1e-12)
    assert got[3] == pytest.approx((7 / 3 * 2 + 2.5) / 3, abs=1e-12)


def test_unseeded_values_are_none_never_zero():
    python_only()
    closes = [float(i) for i in range(1, 6)]
    assert ind.ema(closes, 9) == [None] * 5
    assert ind.rsi_wilder(closes, 14) == [None] * 5
    assert ind.atr_wilder(closes, closes, closes, 14) == [None] * 5
    assert ind.sma(closes, 20) == [None] * 5
    snap = ind.IndicatorSeries("5m").push(make_bars(1)[0])
    assert (snap.ema9, snap.ema44, snap.ema200, snap.rsi14, snap.atr14, snap.vol_ma20_prev) == (None,) * 6
    assert snap.warm is False


# --------------------------------------------------------------------------- numba == python (1e-9)

def test_numba_matches_reference():
    pytest.importorskip("numba", reason="numba not installed in this environment: Python fallback is what runs here")
    bars = make_bars(800, seed=3)
    closes = [b.c for b in bars]
    hs, ls = [b.h for b in bars], [b.l for b in bars]
    ind.set_backend("numba")
    assert ind.active_implementation() == "numba"
    nb = {
        "ema44": ind.ema(closes, 44), "ema200": ind.ema(closes, 200), "ema9": ind.ema(closes, 9),
        "rsi": ind.rsi_wilder(closes, 14), "atr": ind.atr_wilder(hs, ls, closes, 14),
        "sma": ind.sma([float(b.v) for b in bars], 20),
    }
    ind.set_backend("python")
    py = {
        "ema44": ind.ema(closes, 44), "ema200": ind.ema(closes, 200), "ema9": ind.ema(closes, 9),
        "rsi": ind.rsi_wilder(closes, 14), "atr": ind.atr_wilder(hs, ls, closes, 14),
        "sma": ind.sma([float(b.v) for b in bars], 20),
    }
    for k in nb:
        assert [x is None for x in nb[k]] == [x is None for x in py[k]], k
        for a, b in zip(nb[k], py[k]):
            if a is not None:
                assert a == pytest.approx(b, rel=0, abs=1e-9), k


def test_no_gpu_or_parallel_numba_targets_in_source():
    src = open(ind.__file__, encoding="utf-8").read()
    for banned in ("cuda.jit", "numba.cuda", "@cuda", "parallel=True", "prange", "cupy", "import torch"):
        assert banned not in src, banned
    assert "njit(cache=False, nogil=True)" in src


def test_fallback_when_numba_missing(monkeypatch):
    monkeypatch.setattr(ind, "_KERNELS", None)
    monkeypatch.setattr(ind, "_KERNELS_TRIED", True)
    ind.set_backend("auto")
    assert ind.have_numba() is False
    assert ind.active_implementation() == "python"
    assert ind.ema([1, 2, 3, 4], 2)[-1] is not None
    ind.set_backend("numba")
    with pytest.raises(RuntimeError):
        ind.active_implementation()


# --------------------------------------------------------------------------- streaming == batch

def _snap_tuple(s):
    return (s.ema9, s.ema21, s.ema44, s.ema200, s.rsi14, s.atr14, s.vol_ma20_prev, s.warm)


def batch_snapshots(bars, backend_python=True):
    closes = [b.c for b in bars]
    vols = [float(b.v) for b in bars]
    e = {p: ind.ema(closes, p) for p in (9, 21, 44, 200)}
    r = ind.rsi_wilder(closes, 14)
    a = ind.atr_wilder([b.h for b in bars], [b.l for b in bars], closes, 14)
    out = []
    for i in range(len(bars)):
        vp = None
        if i >= 20:
            s = 0.0
            for j in range(i - 20, i):
                s += vols[j]
            vp = s / 20
        out.append((e[9][i], e[21][i], e[44][i], e[200][i], r[i], a[i], vp, (i + 1) >= 600))
    return out


def test_streaming_equals_batch_bit_for_bit():
    python_only()
    bars = make_bars(700)
    series = ind.IndicatorSeries("5m", keep=700)
    pushed = [series.push(b) for b in bars]
    assert [_snap_tuple(s) for s in pushed] == batch_snapshots(bars)


@pytest.mark.parametrize("n_seed", [0, 1, 13, 14, 15, 43, 44, 199, 200, 201, 450])
def test_seed_then_push_equals_batch(n_seed):
    python_only()
    bars = make_bars(520, seed=11)
    series = ind.IndicatorSeries("5m", keep=520)
    series.seed(bars[:n_seed])
    pushed = [series.push(b) for b in bars[n_seed:]]
    expect = batch_snapshots(bars)[n_seed:]
    assert [_snap_tuple(s) for s in pushed] == expect


def test_seed_snapshots_equal_batch_and_numba_seed_close():
    pytest.importorskip("numba")
    bars = make_bars(400, seed=5)
    ind.set_backend("numba")
    s_nb = ind.IndicatorSeries("5m")
    s_nb.seed(bars)
    ind.set_backend("python")
    s_py = ind.IndicatorSeries("5m")
    s_py.seed(bars)
    for a, b in zip(s_nb.snapshots(5), s_py.snapshots(5)):
        for x, y in zip(_snap_tuple(a), _snap_tuple(b)):
            if isinstance(x, float):
                assert x == pytest.approx(y, abs=1e-9)
            else:
                assert x == y


def test_warm_flag_needs_multiple_of_longest_period():
    python_only()
    s = ind.IndicatorSeries("5m", warm_multiple=3)
    bars = make_bars(601)
    flags = [s.push(b).warm for b in bars]
    assert not any(flags[:599]) and flags[599] and flags[600]


def test_partial_series_60m_only_needs_rsi_warmup():
    python_only()
    s = ind.IndicatorSeries("60m", ema_periods=(), warm_multiple=3)
    flags = [s.push(b).warm for b in make_bars(70)]
    assert not flags[58] and flags[59]            # 3 * max(14, 14, 20 volume MA) bars
    assert s.snapshots(1)[0].ema200 is None


def test_snapshots_window_and_order():
    python_only()
    s = ind.IndicatorSeries("5m")
    bars = make_bars(30)
    for b in bars:
        s.push(b)
    got = s.snapshots(7)
    assert [g.ts_open for g in got] == [b.ts_open for b in bars[-7:]]
    assert s.snapshots(0) == ()


def test_vol_ma_excludes_current_bar():
    python_only()
    s = ind.IndicatorSeries("5m")
    bars = make_bars(25)
    snaps = [s.push(b) for b in bars]
    assert snaps[19].vol_ma20_prev is None
    assert snaps[20].vol_ma20_prev == pytest.approx(sum(b.v for b in bars[:20]) / 20)


def test_non_finite_bar_rejected():
    s = ind.IndicatorSeries("5m")
    b = make_bars(1)[0]
    bad = Bar(b.symbol, b.tf, b.ts_open, b.o, b.h, b.l, float("nan"), b.v, "TICKS")
    with pytest.raises(ValueError):
        s.push(bad)


@pytest.mark.parametrize("period", [34, 44, 50])
def test_t1156_ema_periods_of_the_comparison_share_one_reference(period):
    """T-1156 preregistered comparison: every EMA consumer (engine batch and streaming, the shared module, the T-634 study
    tool) gives the same series for the compared periods: None until index period-1, SMA seed, alpha 2/(n+1)."""
    from market_contracts import indicators as shared
    from replay_lab.tools import user_conditions_study as study
    python_only()
    closes = [b.c for b in make_bars(300, seed=3)]
    ref = shared.ema(closes, period)
    assert ref[:period - 1] == [None] * (period - 1)
    assert ref[period - 1] == pytest.approx(sum(closes[:period]) / period, abs=1e-9)
    assert ind.ema(closes, period) == ref
    got = study.ema(closes, period)
    assert len(got) == len(ref)
    assert all((a is None and b is None) or abs(a - b) < 1e-9 for a, b in zip(got, ref))


def test_t1156_engine_streaming_ema44_equals_the_shared_reference():
    from market_contracts import indicators as shared
    python_only()
    bars = make_bars(300, seed=9)
    series = ind.IndicatorSeries("5m", keep=300)
    streamed = [series.push(b).ema44 for b in bars]
    assert streamed == shared.ema([b.c for b in bars], 44)
