"""T-369 (audit C-001, C-004, C-006, C-007, K-010): continuous EMA, one seeding convention, warm-up gates, parity.

Expected values are computed here by plain recursions written from the published definitions (Appel EMA, Wilder RMA/RSI/ATR),
not by calling the production helpers under test.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator.candles import Candle, CandleBuffer, CandleManager
from market_contracts import indicators as MI
from orchestrator.indicators import compute_snapshot, minimum_candles
from orchestrator.ideas import series as S
from signal_engine import indicators as SE

UTC = timezone.utc
T0 = datetime(2026, 9, 1, 3, 45, tzinfo=UTC)


def walk(n: int, seed: int = 7) -> list[tuple[float, float, float, float]]:
    """Deterministic random-walk OHLC rows (open, high, low, close)."""
    rnd, price, rows = random.Random(seed), 24000.0, []
    for _ in range(n):
        o = price
        c = o + rnd.uniform(-12, 12)
        h, l = max(o, c) + rnd.uniform(0, 6), min(o, c) - rnd.uniform(0, 6)
        rows.append((o, h, l, c))
        price = c
    return rows


def candles(rows, minutes: int = 5, closed: bool = True) -> list[Candle]:
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        start = T0 + timedelta(minutes=minutes * i)
        out.append(Candle(start, start + timedelta(minutes=minutes), o, h, l, c, 1000, closed, f"{minutes}m"))
    return out


def ref_ema(values, n):
    """Textbook EMA: seed = mean of the first n values, then a*x + (1-a)*prev. None before index n-1."""
    a, out = 2.0 / (n + 1), [None] * len(values)
    if len(values) < n:
        return out
    cur = sum(values[:n]) / n
    out[n - 1] = cur
    for i in range(n, len(values)):
        cur = a * values[i] + (1 - a) * cur
        out[i] = cur
    return out


def ref_rsi(closes, n=14):
    gains = [max(b - a, 0.0) for a, b in zip(closes, closes[1:])]
    losses = [max(a - b, 0.0) for a, b in zip(closes, closes[1:])]
    ag, al = sum(gains[:n]) / n, sum(losses[:n]) / n
    out = [None] * len(closes)
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n, len(gains)):
        ag, al = (ag * (n - 1) + gains[i]) / n, (al * (n - 1) + losses[i]) / n
        out[i + 1] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def ref_atr(rows, n=14):
    tr = [rows[0][1] - rows[0][2]] + [max(h - l, abs(h - rows[i][3]), abs(l - rows[i][3]))
                                      for i, (_, h, l, _) in enumerate(rows[1:], start=0)]
    cur, out = sum(tr[:n]) / n, [None] * len(rows)
    out[n - 1] = cur
    for i in range(n, len(rows)):
        cur = (cur * (n - 1) + tr[i]) / n
        out[i] = cur
    return out


# ---- (1) C-001 / K-010: the live EMA200 is one continuous EMA, not a re-seeded sliding window -----------------------

def test_buffer_keeps_enough_history_for_a_continuous_ema200():
    assert CandleBuffer.MAX_SIZE >= 600     # 300 re-seeded the EMA200 on its own oldest bars (error up to 25.9 index points)


def test_live_ema200_equals_the_continuous_ema_for_every_bar_of_a_long_session_history():
    rows = walk(2000)
    closes = [r[3] for r in rows]
    full = ref_ema(closes, 200)                      # continuous EMA seeded once at bar 199
    flips_vs_continuous = 0
    all_c = candles(rows)
    manager, live, fed = CandleManager(), [], 0
    for i in range(1000, 2000, 7):                   # the live loop: each refresh adds the new bars, the buffer trims
        manager.update(all_c[fed:i + 1], "5m")
        fed = i + 1
        snap = compute_snapshot(manager.closed_history("5m"), "NIFTY")
        live.append((i, snap.ema_200, snap.close))
    assert manager.buffer("5m").count() == CandleBuffer.MAX_SIZE
    for i, ema_200, close in live:
        # the buffer drops its oldest bars past MAX_SIZE, which moves the SMA seed >= 1300 bars away: |diff| < 0.05
        assert abs(ema_200 - full[i]) < 0.05, (i, ema_200, full[i])
        if (close > ema_200) != (close > full[i]):
            flips_vs_continuous += 1
    assert flips_vs_continuous == 0


def test_the_old_300_bar_window_is_what_failed():
    """Control: the same maths on a 300-bar tail (the old behaviour) misses the continuous EMA200 by far more than 0.05."""
    rows = walk(2000)
    closes = [r[3] for r in rows]
    full = ref_ema(closes, 200)
    worst = max(abs(compute_snapshot(candles(rows[i - 299:i + 1]), "NIFTY").ema_200 - full[i]) for i in range(1000, 2000, 25))
    assert worst > 0.5


# ---- (2) warm-up gates: None, never a partial value ----------------------------------------------------------------

def test_minimum_candles_are_read_from_indicators_yaml_and_enforced():
    need = minimum_candles()
    assert need["EMA_200"] == 200 and need["RSI"] == 28 and need["EMA_50"] == 100
    rows = walk(100)
    snap = compute_snapshot(candles(rows[:60]), "NIFTY")
    assert snap.ema_20 is not None and snap.ema_50 is None and snap.ema_200 is None and snap.rsi is not None
    assert snap.sufficient_data is False
    short = compute_snapshot(candles(rows[:30]), "NIFTY")
    assert short.ema_20 is None and short.bollinger_upper is None      # 30 < 40 (EMA_20 / BOLLINGER_BANDS minimum)
    assert short.rsi is not None and short.supertrend_value is not None   # 30 >= RSI 28, SUPERTREND 14
    assert compute_snapshot(candles(rows[:13]), "NIFTY").supertrend_value is None
    assert compute_snapshot(candles(rows[:27]), "NIFTY").rsi is None
    full = compute_snapshot(candles(walk(260)), "NIFTY")
    assert full.ema_200 is not None and full.sufficient_data is True


def test_shared_module_uses_the_sma_seed_and_returns_none_during_warm_up():
    closes = [r[3] for r in walk(400)]
    mine = MI.ema(closes, 200)
    assert mine[:199] == [None] * 199 and mine[199] == pytest.approx(sum(closes[:200]) / 200, abs=1e-9)
    assert mine[-1] == pytest.approx(ref_ema(closes, 200)[-1], abs=1e-9)
    assert MI.ema([1.0, 2.0], 5) == [None, None]
    rsis = MI.rsi(closes)
    assert rsis[:14] == [None] * 14 and rsis[14] is not None
    hist = MI.macd(closes)[2]
    assert hist[:33] == [None] * 33 and hist[33] is not None


def test_rsi_is_100_without_losses_not_none():
    assert MI.rsi([100.0 + i for i in range(40)])[-1] == 100.0
    assert compute_snapshot(candles([(100 + i, 101 + i, 99 + i, 100 + i) for i in range(40)]), "NIFTY").rsi == 100.0


def test_atr_is_none_until_the_wilder_seed_exists():
    rows = walk(60)
    bars = [S.Bar(T0 + timedelta(minutes=5 * i), o, h, l, c, 1) for i, (o, h, l, c) in enumerate(rows)]
    a = S.atr(bars)
    assert a[:13] == [None] * 13 and a[13] == pytest.approx(ref_atr(rows)[13], abs=1e-9)


# ---- (3) one convention: parity of every EMA/RSI/ATR implementation on a shared fixture ----------------------------

def test_shared_module_ideas_and_signal_engine_agree_on_ema_rsi_atr():
    rows = walk(1200)
    closes, highs, lows = [r[3] for r in rows], [r[1] for r in rows], [r[2] for r in rows]
    cs = candles(rows)
    bars = [S.Bar(T0 + timedelta(minutes=5 * i), o, h, l, c, 1) for i, (o, h, l, c) in enumerate(rows)]

    def same(a, b, tol=1e-6):
        assert len(a) == len(b)
        for x, y in zip(a, b):
            assert (x is None or x != x) == (y is None or y != y)
            if x is not None and x == x:
                assert x == pytest.approx(y, abs=tol)

    for n in (9, 20, 44, 200):
        expected = ref_ema(closes, n)
        same(SE.ema(closes, n), expected)
        same(MI.ema(closes, n), expected)
    same(SE.rsi_wilder(closes, 14), ref_rsi(closes))
    same(MI.rsi(closes, 14), ref_rsi(closes))
    same(SE.atr_wilder(highs, lows, closes, 14), ref_atr(rows))
    same(S.atr(bars, 14), ref_atr(rows))
    snap = compute_snapshot(cs, "NIFTY")   # the Orchestrator snapshot reads the same shared maths
    assert snap.ema_200 == pytest.approx(ref_ema(closes, 200)[-1], abs=1e-6)
    assert snap.rsi == pytest.approx(ref_rsi(closes)[-1], abs=1e-6)
    assert snap.atr == pytest.approx(ref_atr(rows)[-1], abs=1e-6)


def test_15m_regime_input_is_the_continuous_history_not_a_300_bar_window():
    """Audit C-001 leftover (C3): the 15m higher-timeframe EMA200 in pipeline.py re-seeded from latest_closed(300)."""
    from orchestrator.pipeline import higher_timeframe_closed
    rows = walk(2000, seed=11)
    closes = [r[3] for r in rows]
    full = ref_ema(closes, 200)
    all_c = candles(rows, minutes=15)
    manager, fed = CandleManager(), 0
    for i in range(1000, 2000, 9):
        manager.update(all_c[fed:i + 1], "15m")
        fed = i + 1
        closed = higher_timeframe_closed(manager)
        assert len(closed) > 300
        snap = compute_snapshot(closed, "NIFTY")
        assert abs(snap.ema_200 - full[i]) < 0.05, (i, snap.ema_200, full[i])
