"""T-2495: every indicator of the ONE implementation (market_contracts/indicators.py) against an INDEPENDENT reference.

The references below are written here from the published definitions, deliberately in a different style from the
shared module (whole-series formulas, statistics.pstdev, a line-by-line transcription of TradingView Pine ``ta.*``),
so one transcription mistake cannot hide in both:
* EMA: alpha 2/(n+1), seeded with the SMA of the first n values (StockCharts "Moving Averages - Simple and
  Exponential", https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/
  technical-overlays/moving-averages-simple-and-exponential, retrieved 31 Oct 2026; TA-Lib EMA).
* RMA / ATR / RSI: J. Welles Wilder, "New Concepts in Technical Trading Systems" (1978): smoothing
  ``(prev x (n-1) + x) / n`` seeded with the simple mean; TR = max(H-L, |H-Cprev|, |L-Cprev|).
* ADX / DI: Wilder 1978; TA-Lib ``ADX`` lookback 2n-1 (first value at index 2n-1).
* MACD 12/26/9: Appel; TA-Lib seeding (signal = EMA9 of the line seeded on its first 9 defined values).
* Bollinger 20/2: Bollinger, population standard deviation (statistics.pstdev).
* Supertrend: TradingView Pine v5 ``ta.supertrend`` (reference manual, retrieved 31 Oct 2026), transcribed.
* VWAP: session-anchored typical-price VWAP, reset at each session's open (the open from mia/market_schedule.py).
SIMULATED data only; fixed seeds, no clock.

Also (T-2495 web/server parity): mia/tests/fixtures/indicator_parity.json holds the shared module's values on fixed
candles; this file proves the fixture IS the shared module, and mia/web/tests/t2495-indicator-parity.test.js proves the
web chart's copy (mia/web/components/chart/indicators.js) reproduces it. Regenerate after a deliberate maths change:
``python -X utf8 orchestrator/tests/test_t2495_indicator_references.py --write`` (from mia/).
"""
from __future__ import annotations

import json
import random
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

MIA = Path(__file__).resolve().parents[2]
if str(MIA) not in sys.path:  # direct run (--write)
    sys.path.insert(0, str(MIA))

import market_schedule  # noqa: E402
from market_contracts import indicators as MI  # noqa: E402

FIXTURE = MIA / "tests" / "fixtures" / "indicator_parity.json"
IST = timezone(timedelta(hours=5, minutes=30))
TOL = 1e-9


def walk(n: int, seed: int, start: float = 24000.0):
    rnd, p, rows = random.Random(seed), start, []
    for _ in range(n):
        o = p
        c = o + rnd.uniform(-14, 14)
        rows.append((max(o, c) + rnd.uniform(0, 7), min(o, c) - rnd.uniform(0, 7), c, float(rnd.randint(100, 900))))
        p = c
    return [r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows], [r[3] for r in rows]


def same(actual, expected, tol=TOL):
    assert len(actual) == len(expected)
    for i, (a, e) in enumerate(zip(actual, expected)):
        assert (a is None) == (e is None), (i, a, e)
        if a is not None:
            assert abs(a - e) <= tol * max(1.0, abs(e)), (i, a, e)


# ---- independent references (textbook definitions) -----------------------------------------------------------------

def ref_ema(x, n):
    out = [None] * len(x)
    if len(x) < n:
        return out
    k = 2 / (n + 1)
    out[n - 1] = statistics.fmean(x[:n])
    for i in range(n, len(x)):
        out[i] = out[i - 1] + k * (x[i] - out[i - 1])
    return out


def ref_wilder(x, n):
    out = [None] * len(x)
    if len(x) < n:
        return out
    out[n - 1] = statistics.fmean(x[:n])
    for i in range(n, len(x)):
        out[i] = out[i - 1] + (x[i] - out[i - 1]) / n
    return out


def ref_tr(h, l, c):  # noqa: E741
    return [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]


def ref_rsi(c, n):
    d = [c[i] - c[i - 1] for i in range(1, len(c))]
    ag, al = ref_wilder([max(v, 0.0) for v in d], n), ref_wilder([max(-v, 0.0) for v in d], n)
    out = [None]
    for g, lo in zip(ag, al):
        out.append(None if g is None else (100.0 if lo == 0 else 100 - 100 / (1 + g / lo)))
    return out


def ref_adx(h, l, c, n):  # noqa: E741
    """Wilder: +DM/-DM/TR smoothed (Wilder RMA; the DI ratio is the same as with his running sums), DX, ADX = RMA(DX)."""
    pdm = [0.0] * len(c)
    mdm = [0.0] * len(c)
    tr = [0.0] * len(c)
    for i in range(1, len(c)):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm[i] = up if up > dn and up > 0 else 0.0
        mdm[i] = dn if dn > up and dn > 0 else 0.0
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    st, sp, sm = ref_wilder(tr[1:], n), ref_wilder(pdm[1:], n), ref_wilder(mdm[1:], n)
    dx = []
    for t, p, m in zip(st, sp, sm):
        if t is None:
            dx.append(None)
            continue
        pdi, mdi = 100 * p / t, 100 * m / t
        dx.append(100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0.0)
    out = [None] * len(c)
    first = n - 1                       # dx index of bar n
    smooth = ref_wilder(dx[first:], n)
    for j, v in enumerate(smooth):
        out[first + j + 1] = v
    return out


def ref_supertrend(h, l, c, n, m):  # noqa: E741
    """Pine v5 ta.supertrend, transcribed (Pine direction -1 = up; returned here as +1 = line under price)."""
    atr = ref_wilder(ref_tr(h, l, c), n)
    st, dirs = [None] * len(c), [None] * len(c)
    prev_up = prev_lo = prev_st = None
    for i in range(len(c)):
        if atr[i] is None:
            continue
        src = (h[i] + l[i]) / 2
        upper, lower = src + m * atr[i], src - m * atr[i]
        if prev_lo is not None:
            lower = lower if (lower > prev_lo or c[i - 1] < prev_lo) else prev_lo
            upper = upper if (upper < prev_up or c[i - 1] > prev_up) else prev_up
        if prev_st is None:
            direction = -1 if c[i] >= lower else 1   # seed bar (n-1); shared module's seed, washed out by bar 2n
        elif prev_st == prev_up:
            direction = -1 if c[i] > upper else 1
        else:
            direction = 1 if c[i] < lower else -1
        value = lower if direction == -1 else upper
        st[i], dirs[i] = value, -direction
        prev_up, prev_lo, prev_st = upper, lower, value
    valid = 2 * n                         # the shared module exposes from bar 2n (seed-independent by then)
    return [v if i >= valid else None for i, v in enumerate(st)], [d if i >= valid else None for i, d in enumerate(dirs)]


# ---- the shared module vs the references ----------------------------------------------------------------------------

@pytest.mark.parametrize("seed", [1, 7, 42])
def test_ema_rsi_atr_match_the_textbook_definitions(seed):
    h, l, c, _ = walk(400, seed)
    for n in (9, 20, 50, 200):
        same(MI.ema(c, n), ref_ema(c, n))
    same(MI.rsi(c, 14), ref_rsi(c, 14))
    same(MI.atr(h, l, c, 14), ref_wilder(ref_tr(h, l, c), 14))
    same(MI.true_range(h, l, c), ref_tr(h, l, c))


@pytest.mark.parametrize("seed", [1, 7, 42])
def test_adx_matches_wilder_with_the_ta_lib_lookback(seed):
    h, l, c, _ = walk(300, seed)
    same(MI.adx(h, l, c, 14), ref_adx(h, l, c, 14))


def test_adx_exists_on_the_last_bar_of_exactly_two_periods():
    """T-2495 regression: the shared module (and the web copy) asked for 2n+1 bars; TA-Lib's ADX lookback is 2n-1, so
    28 bars of ADX(14) have one value (index 27). The old guard returned all None."""
    h, l, c, _ = walk(28, 3)
    out = MI.adx(h, l, c, 14)
    assert out[:27] == [None] * 27 and out[27] is not None
    assert out[27] == pytest.approx(ref_adx(h, l, c, 14)[27], abs=1e-9)
    assert MI.adx(h[:27], l[:27], c[:27], 14) == [None] * 27


def test_replay_selection_adx_copy_equals_the_shared_adx():
    """The duplicate ADX in replay_lab/selection/regime.py (owned by the backtest engine) must give the shared result;
    T-2495 records it for consolidation (one implementation)."""
    from orchestrator.ideas.series import Bar
    from replay_lab.selection import regime as sel
    h, l, c, _ = walk(120, 9)
    t0 = datetime(2026, 1, 1, tzinfo=IST)
    bars = [Bar(t0 + timedelta(days=i), c[i], h[i], l[i], c[i], 0.0) for i in range(len(c))]
    for period in (14, 10):
        same(sel.adx(bars, period), MI.adx(h, l, c, period))
        same(sel.adx(bars[:2 * period], period), MI.adx(h[:2 * period], l[:2 * period], c[:2 * period], period))


def test_macd_matches_appel_with_ta_lib_seeding():
    _, _, c, _ = walk(200, 11)
    line_ref = [None if a is None or b is None else a - b for a, b in zip(ref_ema(c, 12), ref_ema(c, 26))]
    sig_ref = [None] * len(c)
    sig_ref[25:] = ref_ema(line_ref[25:], 9)
    hist_ref = [None if a is None or b is None else a - b for a, b in zip(line_ref, sig_ref)]
    line, sig, hist = MI.macd(c)
    same(line, line_ref)
    same(sig, sig_ref)
    same(hist, hist_ref)
    assert hist[32] is None and hist[33] is not None


def test_bollinger_uses_the_population_standard_deviation():
    _, _, c, _ = walk(120, 13)
    mid, up, lo = MI.bollinger(c, 20, 2.0)
    for i in range(19, len(c)):
        w = c[i - 19:i + 1]
        assert mid[i] == pytest.approx(statistics.fmean(w), abs=1e-9)
        assert up[i] == pytest.approx(statistics.fmean(w) + 2 * statistics.pstdev(w), abs=1e-9)
        assert lo[i] == pytest.approx(statistics.fmean(w) - 2 * statistics.pstdev(w), abs=1e-9)


@pytest.mark.parametrize("seed,period,mult", [(1, 7, 3.0), (5, 10, 3.0), (17, 7, 2.0)])
def test_supertrend_matches_the_pine_transcription(seed, period, mult):
    h, l, c, _ = walk(400, seed)
    line, direction, cross = MI.supertrend(h, l, c, period, mult)
    ref_line, ref_dir = ref_supertrend(h, l, c, period, mult)
    same(line, ref_line)
    assert direction == ref_dir
    flips = [i for i in range(2 * period + 1, len(c)) if direction[i] != direction[i - 1]]
    assert flips and all(cross[i] for i in flips)


def _session_bars(day: date, count: int, seed: int):
    """5-minute candles from the session open market_schedule gives for ``day`` (never a hard-coded 09:15)."""
    opened = market_schedule.session_open_at(day, any_day=True)
    assert opened is not None
    h, l, c, v = walk(count, seed)
    return [(opened + timedelta(minutes=5 * i), h[i], l[i], c[i], v[i]) for i in range(count)]


def test_session_vwap_is_anchored_at_each_session_open_from_market_schedule():
    rows = _session_bars(date(2026, 10, 29), 75, 21) + _session_bars(date(2026, 10, 30), 30, 22)
    out = MI.session_vwap([r[1] for r in rows], [r[2] for r in rows], [r[3] for r in rows], [r[4] for r in rows],
                          [r[0].astimezone(IST).date() for r in rows])
    for i, r in enumerate(rows):
        day = [x for x in rows[:i + 1] if x[0].astimezone(IST).date() == r[0].astimezone(IST).date()]
        tp = [(x[1] + x[2] + x[3]) / 3 for x in day]
        ref = sum(t * x[4] for t, x in zip(tp, day)) / sum(x[4] for x in day)
        assert out[i] == pytest.approx(ref, abs=1e-9), i
    first_of_day2 = 75
    assert out[first_of_day2] == pytest.approx((rows[75][1] + rows[75][2] + rows[75][3]) / 3, abs=1e-9)
    assert MI.session_vwap([1.0], [1.0], [1.0], [0.0], ["d"]) == [None]   # an index (no volume): never faked


# ---- web/server parity fixture --------------------------------------------------------------------------------------

def build_fixture() -> dict:
    """The shared module's values on fixed candles, the expectation the web chart's indicators.js is held to."""
    cases = []
    specs = [("walk_2_sessions", 140, 31), ("adx_exactly_2n", 28, 32)]
    for name, count, seed in specs:
        h, l, c, v = walk(count, seed)
        day1 = market_schedule.session_open_at(date(2026, 10, 29), any_day=True)
        day2 = market_schedule.session_open_at(date(2026, 10, 30), any_day=True)
        times = [day1 + timedelta(minutes=5 * i) for i in range(min(count, 75))] + \
                [day2 + timedelta(minutes=5 * i) for i in range(max(0, count - 75))]
        cases.append(_case(name, h, l, c, v, times))
    # a flat window: average gain and loss both 0 -> RSI 100 (T-958's one flat-price rule)
    flat = [100.0] * 20 + [100.0 + 0.5 * i for i in range(1, 11)]
    t0 = market_schedule.session_open_at(date(2026, 10, 29), any_day=True)
    cases.append(_case("flat_then_rising", [x + 0.25 for x in flat], [x - 0.25 for x in flat], flat, [500.0] * 30,
                       [t0 + timedelta(minutes=5 * i) for i in range(30)]))
    return {"source": "market_contracts/indicators.py (T-2495)", "cases": cases}


def _case(name, h, l, c, v, times):  # noqa: E741
    mid, up, lo = MI.bollinger(c, 20, 2.0)
    epoch = [int(t.timestamp()) for t in times]
    return {
        "name": name, "time": epoch, "high": h, "low": l, "close": c, "volume": v,
        "expected": {
            "ema9": MI.ema(c, 9), "ema20": MI.ema(c, 20), "ema50": MI.ema(c, 50), "rsi14": MI.rsi(c, 14),
            "atr14": MI.atr(h, l, c, 14), "adx14": MI.adx(h, l, c, 14), "vol_sma20": MI.sma(v, 20),
            "bb_mid": mid, "bb_upper": up, "bb_lower": lo,
            "vwap": MI.session_vwap(h, l, c, v, [t.astimezone(IST).date() for t in times]),
        },
    }


def test_the_web_parity_fixture_is_the_shared_module():
    stored = json.loads(FIXTURE.read_text(encoding="utf-8"))
    built = json.loads(json.dumps(build_fixture()))
    assert [c["name"] for c in stored["cases"]] == [c["name"] for c in built["cases"]]
    for s, b in zip(stored["cases"], built["cases"]):
        for key in ("time", "high", "low", "close", "volume"):
            assert s[key] == b[key], (s["name"], key)
        for key, values in b["expected"].items():
            same(s["expected"][key], values, 1e-12)
    flat = next(c for c in stored["cases"] if c["name"] == "flat_then_rising")
    assert flat["expected"]["rsi14"][14] == 100.0
    adx = next(c for c in stored["cases"] if c["name"] == "adx_exactly_2n")["expected"]["adx14"]
    assert adx[27] is not None


if __name__ == "__main__" and "--write" in sys.argv:
    FIXTURE.write_text(json.dumps(build_fixture(), indent=None, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {FIXTURE}")
