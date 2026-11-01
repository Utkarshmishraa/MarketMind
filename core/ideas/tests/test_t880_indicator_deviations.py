"""T-880 (industry-standard audit, 16 Oct 2026): the remaining indicator deviations.

Fixed here: (1) market-data's trend_strength normalised the EMA distance by AlphaTrend's SMA-of-true-range ATR, not
Wilder's ATR (the industry definition): it now reads the one shared Wilder ATR. (2) the Supertrend 7 / 3 was an uncited
default in the shared function and a literal in the ideas snapshot and the option chart: the shared function has no
default any more and both callers read config/indicators.yaml SUPERTREND parameters (a configured choice).
Old code: trend_strength differed from the Wilder value below, MI.supertrend(h, l, c) ran with 7 / 3 and the snapshot
ignored the config. SIMULATED bars; no Kite."""
from __future__ import annotations

import math

import pytest

from ideas import indicators as snapshot
from market_data import signals as sg
from shared.contracts import indicators as MI


def _bars():
    out, price = [], 100.0
    for i in range(40):
        rng = 1.0 + (i % 7) * 0.9                         # uneven ranges: SMA and Wilder ATR differ
        price += (-1) ** i * 0.4 + 0.3
        out.append([i, price + rng, price - rng * 0.6, price])
    return out


def test_trend_strength_uses_wilder_atr():
    bars = _bars()
    ema = MI.ema([b[3] for b in bars], 21)[-1]
    wilder = MI.atr([b[1] for b in bars], [b[2] for b in bars], [b[3] for b in bars], 14)[-1]
    sma = sg.atr_series(bars, 14)[-1]
    assert abs(wilder - sma) > 0.01                       # the fixture tells the two apart
    want = round(math.tanh((bars[-1][3] - ema) / wilder), 3)
    assert sg.trend_strength(bars, 21, 14)["strength"] == want      # old code: the SMA-ATR value
    assert want != round(math.tanh((bars[-1][3] - ema) / sma), 3)


def test_supertrend_has_no_uncited_default():
    with pytest.raises(TypeError):
        MI.supertrend([1.0] * 30, [0.5] * 30, [0.8] * 30)  # old code: silently 7 / 3


def test_the_snapshot_reads_its_supertrend_setting_from_config(monkeypatch):
    assert snapshot.supertrend_params() == (7, 3.0)       # config/indicators.yaml SUPERTREND parameters
    seen = []
    real = MI.supertrend
    monkeypatch.setattr(snapshot, "_supertrend_params", (10, 2.5))
    monkeypatch.setattr(snapshot._mi, "supertrend", lambda h, l, c, p, m: (seen.append((p, m)), real(h, l, c, p, m))[1])
    from ideas.option_charts import chart_projection
    from types import SimpleNamespace
    from datetime import datetime, timedelta, timezone
    t0 = datetime(2026, 11, 2, 4, 0, tzinfo=timezone.utc)
    candles = [SimpleNamespace(open_time=t0 + timedelta(minutes=5 * i), open=100.0, high=101.0 + i % 3, low=99.0,
                               close=100.0 + (i % 5) * 0.3, volume=10.0) for i in range(30)]
    chart_projection(candles, {"tradingsymbol": "NIFTY26N0324400CE"}, "5m")
    assert seen == [(10, 2.5)]                            # old code: the literal 7, 3
