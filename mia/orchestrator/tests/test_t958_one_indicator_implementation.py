"""T-958: ONE Python indicator implementation, market_contracts/indicators.py.

(1) The shared module against hand-computed fixtures written from the published definitions (audit W1-C section 1):
    SMA-seeded EMA and Wilder RMA, TR with H-L on the first bar, Wilder ATR/RSI, the one flat-price RSI rule (100),
    TA-Lib MACD seeding (histogram from index 33), population-sd Bollinger, typical-price VWAP with session reset,
    the T-875 Supertrend fixture and the audit oracle's ADX.
(2) Every former MIA copy now returns exactly the shared result (bit for bit): the signal engine's Python path and its
    streaming IndicatorSeries, the ideas engine's Bar adapters and direct imports, the Orchestrator technical snapshot
    and the option chart projection. The server side is checked in server/tests/test_wilder_indicators.py.
SIMULATED data only."""
from __future__ import annotations

import ast
import importlib.util
import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from market_contracts import indicators as MI

MIA = Path(__file__).resolve().parents[2]
FIXTURES = MIA / "tests" / "fixtures"
ORACLE = MIA.parent / "docs" / "audit" / "2026-10" / "tools" / "C" / "oracle.py"
T0 = datetime(2026, 9, 1, 3, 45, tzinfo=timezone.utc)


def walk(n: int = 600, seed: int = 5):
    rnd, p, rows = random.Random(seed), 24000.0, []
    for _ in range(n):
        o = p
        c = o + rnd.uniform(-12, 12)
        rows.append((o, max(o, c) + rnd.uniform(0, 6), min(o, c) - rnd.uniform(0, 6), c, float(rnd.randint(100, 900))))
        p = c
    return rows


def cols(rows):
    return [r[1] for r in rows], [r[2] for r in rows], [r[3] for r in rows], [r[4] for r in rows]


# ---- (1) the shared module, hand-computed --------------------------------------------------------------------------

def test_sma_ema_rma_seed_with_the_simple_mean_and_stay_none_during_warm_up():
    assert MI.sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]
    # EMA(3): seed mean(1, 2, 3) = 2 at index 2; alpha 0.5: 0.5 x 4 + 0.5 x 2 = 3, then 4, 5
    assert MI.ema([1, 2, 3, 4, 5, 6], 3) == [None, None, 2.0, 3.0, 4.0, 5.0]
    # RMA(2): seed (2 + 6) / 2 = 4; (4 x 1 + 2) / 2 = 3
    assert MI.rma([2.0, 6.0, 2.0], 2) == [None, 4.0, 3.0]
    assert MI.wilder is MI.rma
    assert MI.ema([1.0, 2.0], 5) == [None, None]


def test_true_range_and_wilder_atr():
    highs, lows, closes = [102, 96, 97], [100, 94, 95], [100, 95, 96]
    # bar 0: H-L = 2; bar 1: max(2, |96-100| 4, |94-100| 6) = 6; bar 2: max(2, 2, 0) = 2
    assert MI.true_range(highs, lows, closes) == [2, 6, 2]
    assert MI.atr(highs, lows, closes, 2) == [None, 4.0, 3.0]


def test_wilder_rsi_and_the_one_flat_price_rule():
    # deltas +1, -1, +2; seed ag = 0.5, al = 0.5 -> 50; then ag = (0.5 + 2) / 2 = 1.25, al = 0.25 -> RS 5 -> 83.33
    out = MI.rsi([10, 11, 10, 12], 2)
    assert out[:2] == [None, None] and out[2] == 50.0 and out[3] == pytest.approx(100 - 100 / 6)
    assert MI.rsi([5.0] * 6, 2) == [None, None, 100.0, 100.0, 100.0, 100.0]   # flat: average loss 0 -> 100
    assert MI.rsi([1.0, 2.0, 3.0, 4.0], 2)[-1] == 100.0
    assert MI.rsi([4.0, 3.0, 2.0, 1.0], 2)[-1] == 0.0
    assert MI.rsi([1.0, 2.0], 2) == [None, None]
    rsis, ag, al = MI.rsi_core([10, 11, 10, 12], 2)
    assert rsis == out and (ag, al) == (1.25, 0.25)
    assert MI.rsi_core([1.0], 2) == ([None], None, None)


def test_macd_is_ta_lib_seeded():
    # a linear ramp: an SMA-seeded EMA(n) sits exactly (n-1)/2 under the price, so line = 12.5 - 5.5 = 7 from index 25,
    # the signal (seeded on the first 9 line values) is 7 from index 33 and the histogram 0 from index 33
    closes = [float(i) for i in range(60)]
    line, signal, hist = MI.macd(closes)
    assert line[:25] == [None] * 25 and all(v == pytest.approx(7.0) for v in line[25:])
    assert signal[:33] == [None] * 33 and signal[33] == pytest.approx(7.0)
    assert hist[:33] == [None] * 33 and all(v == pytest.approx(0.0, abs=1e-9) for v in hist[33:])


def test_bollinger_uses_the_population_standard_deviation():
    mid, up, lo = MI.bollinger([1.0, 2.0, 3.0, 4.0, 5.0], 5, 2.0)
    assert mid[:4] == [None] * 4 and mid[4] == 3.0
    assert up[4] == pytest.approx(3 + 2 * math.sqrt(2)) and lo[4] == pytest.approx(3 - 2 * math.sqrt(2))  # var 10/5


def test_vwap_typical_price_zero_volume_and_session_reset():
    assert MI.vwap([12], [6], [12], [100]) == pytest.approx(10.0)            # (12 + 6 + 12) / 3, not the close
    assert MI.vwap([101, 101], [99, 99], [100, 100], [0, 0]) is None        # an index: unavailable, never faked
    v, sigma = MI.vwap_sigma([3, 9], [3, 9], [3, 9], [1, 1])
    assert (v, sigma) == (6.0, 3.0)
    out = MI.session_vwap([3, 9, 30, 30], [3, 9, 30, 30], [3, 9, 30, 30], [1, 1, 0, 2], ["d1", "d1", "d2", "d2"])
    assert out == [3.0, 6.0, None, 30.0]


def test_session_vwap_matches_the_owner_fixture():
    fx = json.loads((FIXTURES / "vwap_parity.json").read_text(encoding="utf-8"))
    rows = fx["candles"]
    ist = timezone(timedelta(hours=5, minutes=30))
    got = MI.session_vwap([r["high"] for r in rows], [r["low"] for r in rows], [r["close"] for r in rows],
                          [r["volume"] for r in rows], [datetime.fromtimestamp(r["time"], ist).date() for r in rows])
    for g, e in zip(got, fx["expected"]):
        assert (g is None and e is None) or abs(g - e) < 1e-6


def test_supertrend_matches_the_t875_fixture():
    for case in json.loads((FIXTURES / "supertrend_parity.json").read_text(encoding="utf-8"))["cases"]:
        line, direction, crossover = MI.supertrend(case["high"], case["low"], case["close"], case["period"],
                                                   case["multiplier"])
        for i, exp in enumerate(case["expected"]):
            if exp is None:
                assert line[i] is None and direction[i] is None and crossover[i] is None, (case["name"], i)
            else:
                assert abs(line[i] - exp[0]) < 1e-6 and direction[i] == exp[1], (case["name"], i)
                if i > 0 and case["expected"][i - 1] is not None:
                    assert crossover[i] == (exp[1] != case["expected"][i - 1][1]), (case["name"], i)


def test_adx_and_rsi_atr_match_the_independent_audit_oracle():
    if not ORACLE.exists():
        pytest.skip("audit oracle not present in this checkout")
    spec = importlib.util.spec_from_file_location("audit_oracle_c_t958", ORACLE)
    o = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(o)
    h, l, c, _ = cols(walk())

    def same(a, b):
        for x, y in zip(a, b):
            assert (x is None) == (y != y) and (x is None or abs(x - y) < 1e-9), (x, y)

    same(MI.adx(h, l, c, 14), o.adx_wilder(h, l, c, 14)[0])
    same(MI.rsi(c, 14), o.rsi_wilder(c, 14))
    same(MI.atr(h, l, c, 14), o.atr_wilder(h, l, c, 14))
    same(MI.ema(c, 200), o.ema_sma_seed(c, 200))
    same(MI.macd(c)[2], o.macd(c, seed="sma")[2])
    same(MI.bollinger(c, 20, 2.0)[1], o.bollinger(c, 20, 2.0)[1])


def test_roc_and_period_validation():
    assert MI.roc([100.0] * 14 + [110.0], 14) == pytest.approx(10.0)
    assert MI.roc([100.0] * 14, 14) is None
    with pytest.raises(ValueError):
        MI.ema([1.0, 2.0], 0)


def test_the_shared_module_imports_the_standard_library_only():
    tree = ast.parse((MIA / "market_contracts" / "indicators.py").read_text(encoding="utf-8"))
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= {"__future__", "math", "typing"}, mods


# ---- (2) every former copy returns the shared result ---------------------------------------------------------------

def test_signal_engine_python_path_and_streaming_equal_the_shared_module():
    from signal_engine import indicators as SE
    from signal_engine.types import Bar
    rows = walk(700)
    h, l, c, v = cols(rows)
    SE.set_backend("python")
    try:
        assert SE.ema(c, 200) == MI.ema(c, 200) and SE.sma(v, 20) == MI.sma(v, 20)
        assert SE.rsi_wilder(c, 14) == MI.rsi(c, 14) and SE.atr_wilder(h, l, c, 14) == MI.atr(h, l, c, 14)
        series = SE.IndicatorSeries("5m", keep=len(rows))
        bars = [Bar("NIFTY", "5m", T0 + timedelta(minutes=5 * i), r[0], r[1], r[2], r[3], int(r[4]), "TICKS")
                for i, r in enumerate(rows)]
        snaps = [series.push(b) for b in bars]
    finally:
        SE.set_backend("auto")
    assert [s.ema200 for s in snaps] == MI.ema(c, 200) and [s.ema9 for s in snaps] == MI.ema(c, 9)
    assert [s.rsi14 for s in snaps] == MI.rsi(c, 14) and [s.atr14 for s in snaps] == MI.atr(h, l, c, 14)


def test_ideas_engine_reads_the_shared_module():
    from orchestrator.ideas import early_exit, equity, series
    from replay_lab.backtest import engine
    from replay_lab.selection import regime
    assert equity.ema is MI.ema and equity.rsi is MI.rsi and equity.macd is MI.macd
    assert early_exit.ema is MI.ema and engine.ema is MI.ema and regime.ema is MI.ema and regime.adx is MI.adx   # T-2496: regime's own ADX deleted
    for gone in ("ema", "rsi", "wilder", "macd_histogram", "true_range"):
        assert not hasattr(series, gone), f"ideas.series.{gone} is a retired copy (T-958)"
    rows = walk(400)
    h, l, c, v = cols(rows)
    bars = [series.Bar(T0 + timedelta(minutes=5 * i), r[0], r[1], r[2], r[3], r[4]) for i, r in enumerate(rows)]
    assert series.atr(bars, 14) == MI.atr(h, l, c, 14)
    assert series.session_vwap(bars) == MI.session_vwap(h, l, c, v, [b.session for b in bars])


def test_orchestrator_snapshot_and_option_chart_read_the_shared_module():
    from orchestrator import indicators as OI
    from orchestrator.candles import Candle
    from orchestrator.option_charts import chart_projection
    for gone in ("ema", "ema_series", "atr", "atr_series", "rsi", "rsi_series", "true_range", "vwap", "vwap_bands",
                 "supertrend", "supertrend_series", "bollinger_bands", "roc"):
        assert not hasattr(OI, gone), f"orchestrator.indicators.{gone} is a retired copy (T-958)"
    rows = walk(400)
    h, l, c, v = cols(rows)
    cs = [Candle(T0 + timedelta(minutes=5 * i), T0 + timedelta(minutes=5 * i + 5), r[0], r[1], r[2], r[3], r[4], True,
                 "5m") for i, r in enumerate(rows)]
    snap = OI.compute_snapshot(cs, "NIFTY", session_candles=cs[-75:])
    assert snap.ema_20 == MI.ema(c, 20)[-1] and snap.ema_50 == MI.ema(c, 50)[-1] and snap.ema_200 == MI.ema(c, 200)[-1]
    assert snap.rsi == MI.rsi(c, 14)[-1] and snap.atr == MI.atr(h, l, c, 14)[-1] and snap.roc_14 == MI.roc(c, 14)
    line, direction, crossover = MI.supertrend(h, l, c, 7, 3.0)
    assert (snap.supertrend_value, snap.supertrend_direction, snap.supertrend_crossover) == (line[-1], direction[-1],
                                                                                            crossover[-1])
    mid, up, lo = MI.bollinger(c[-20:], 20, 2.0)
    assert (snap.bollinger_middle, snap.bollinger_upper, snap.bollinger_lower) == (mid[-1], up[-1], lo[-1])
    vw, sigma = MI.vwap_sigma(h[-75:], l[-75:], c[-75:], v[-75:])
    assert snap.vwap == vw and snap.vwap_upper_2 == vw + 2 * sigma and snap.vwap_lower_1 == vw - sigma

    proj = chart_projection(cs, {"underlying": "NIFTY"}, "5m")
    times = [int(x.open_time.timestamp()) for x in cs]
    want = {t: e for t, e in zip(times, MI.ema(c, 20)) if e is not None}
    assert {p["time"]: p["value"] for p in proj["ema"]["20"]} == want
    assert {p["time"]: p["value"] for p in proj["rsi"]} == {t: r for t, r in zip(times, MI.rsi(c, 14)) if r is not None}
