"""Swing setups study: the signals read only past bars, the stats are worked out by hand, a trade pays the fee and a stop fills."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from backtest.tools import swing_setups_study as ss


def _series(n=120, drift=0.5):
    c = 100 + np.arange(n) * drift
    return c, c + 0.2, c - 0.2, c + 0.1


def test_break20_signal_ignores_later_bars():
    o, h, l, c = _series()
    base = ss.signal_days(o, h, l, c, "break20")
    assert base, "a steady rise breaks its 20-session high"
    o2, h2, l2, c2 = (a.copy() for a in (o, h, l, c))
    c2[100:], h2[100:], l2[100:], o2[100:] = 50.0, 51.0, 49.0, 50.0
    assert [t for t in ss.signal_days(o2, h2, l2, c2, "break20") if t < 99] == [t for t in base if t < 99]


def test_ema_cross_fires_once_on_the_turn():
    c = np.concatenate([np.linspace(100, 80, 60), np.linspace(80, 110, 60)])
    sig = ss.signal_days(c, c + 1, c - 1, c, "ema_cross")
    assert len(sig) == 1 and 60 <= sig[0] <= 80


def test_stats_hand_worked():
    d = date(2024, 1, 1)
    rows = [{"net_pct": v, "entry": d + timedelta(days=i), "exit": d + timedelta(days=i + 1), "held": 2} for i, v in enumerate([2.0, -1.0, 3.0, -4.0])]
    s = ss.stats(rows)
    assert (s["n"], s["win_rate"], s["profit_factor"], s["max_drawdown_pct"]) == (4, 50.0, 1.0, 4.0)
    assert s["avg_win_pct"] == 2.5 and s["avg_loss_pct"] == -2.5


def test_trades_charge_the_fee_and_stop_out():
    o, h, l, c = _series(80)
    atr = np.full(80, 1.0)
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(80)]
    got = ss.trades_of(o, h, l, c, atr, days, [60], "hold 2", lambda d: 0.1)
    assert len(got) == 1 and got[0]["held"] == 2 and abs(got[0]["net_pct"] - ((c[62] - o[61]) / o[61] * 100 - 0.1)) < 1e-9
    l2 = l.copy()
    l2[61] = 0.0                     # the next bar trades through the stop: filled at the stop, not held
    got = ss.trades_of(o, h, l2, c, atr, days, [60], "hold 2", lambda d: 0.0)
    assert got[0]["reason"] == "stop" and got[0]["net_pct"] < 0
