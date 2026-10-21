"""T-875 (industry-standard audit 16 Oct 2026): the live Supertrend (now market_contracts/indicators.py, T-958; the chart's
chart-v2/indicators.js) flipped direction when the close crossed the PREVIOUS bar's final band; the standard
(Olivier Seban's definition as implemented in TradingView's ta.supertrend, and our own research tool
replay_lab/tools/user_conditions_study.py) compares the close with the CURRENT final band. SIMULATED random walks."""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from orchestrator.candles import Candle
from market_contracts import indicators as MI
from orchestrator.ideas.series import Bar
from replay_lab.tools import user_conditions_study as ref


def supertrend_series(candles, period, multiplier):
    """The shared Supertrend (market_contracts.indicators, T-958) as per-bar points (None before bar 2 x period)."""
    line, direction, crossover = MI.supertrend([c.high for c in candles], [c.low for c in candles],
                                               [c.close for c in candles], period, multiplier)
    return [None if d is None else SimpleNamespace(value=v, direction=d, crossover=x)
            for v, d, x in zip(line, direction, crossover)]


def walk(seed: int, n: int = 400):
    rng = random.Random(seed)
    t0 = datetime(2026, 10, 1, 3, 45, tzinfo=timezone.utc)
    price, candles, bars = 100.0, [], []
    for i in range(n):
        o = price
        c = max(1.0, o + rng.gauss(0, 0.8))
        h, l = max(o, c) + abs(rng.gauss(0, 0.4)), min(o, c) - abs(rng.gauss(0, 0.4))
        t = t0 + timedelta(minutes=5 * i)
        candles.append(Candle(t, t + timedelta(minutes=5), o, h, l, c, 1000, True, "5m"))
        bars.append(Bar(t, o, h, l, c, 1000))
        price = c
    return candles, bars


def test_t875_direction_matches_the_standard_after_the_first_flip():
    for seed in range(12):
        candles, bars = walk(seed)
        ours = [p.direction if p else None for p in supertrend_series(candles, 7, 3.0)]
        _, standard = ref.supertrend(bars, 7, 3.0)
        # seeding differs (the standard starts DOWN); compare from the first bar where both have flipped once
        start = next(i for i in range(15, len(bars)) if ours[i] is not None and standard[i] is not None
                     and ours[i] == standard[i] and ours[i] != ours[i - 1])
        assert ours[start:] == standard[start:], f"seed {seed}: Supertrend direction differs from the standard"


def test_t875_flip_on_the_current_band_when_the_close_sits_between_the_two_bands():
    """A down-trend, then one very wide bar closing just BELOW the previous upper band but above the current (tightened)
    one: the standard flips UP on that bar; the old code (previous band) stayed DOWN."""
    t0 = datetime(2026, 10, 1, 3, 45, tzinfo=timezone.utc)
    rows, price = [], 100.0
    for i in range(40):                                   # a gentle down-trend with small bars
        o, c = price, price - 0.05
        rows.append((o, o + 0.2, c - 0.2, c))
        price = c
    def build(extra):
        cs, bs = [], []
        for i, (o, h, l, c) in enumerate(rows + extra):
            t = t0 + timedelta(minutes=5 * i)
            cs.append(Candle(t, t + timedelta(minutes=5), o, h, l, c, 1000, True, "5m"))
            bs.append(Bar(t, o, h, l, c, 1000))
        return cs, bs
    cs, _ = build([])
    last = supertrend_series(cs, 7, 3.0)[-1]
    assert last is not None and last.direction == -1
    close = last.value - 0.05                             # just below the previous (upper) band
    cs, bs = build([(price, close, close - 40.0, close)])  # range 40 >> 36 x ATR: the band tightens below the close
    ours = supertrend_series(cs, 7, 3.0)[-1]
    _, standard = ref.supertrend(bs, 7, 3.0)
    assert standard[-1] == 1                              # the standard flips up on this bar
    assert ours.direction == 1 and ours.crossover is True  # old code: -1 (compared with the previous band)
