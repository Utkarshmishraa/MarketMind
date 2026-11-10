"""The evening-list analysis (backtest.sandbox.lane_evening): components at the evening close, the next day's trigger
and move, the proposed order and the top-12 cut. SYNTHETIC bars and rows. Fails on the code before it (no module)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backtest.core.data import Bar
from backtest.sandbox import lane_evening as le

IST = timezone(timedelta(hours=5, minutes=30))


def test_a_steady_uptrend_agrees_for_ce_and_not_for_pe():
    closes = [100 + i for i in range(60)]
    highs, lows = [c + 0.5 for c in closes], [c - 0.5 for c in closes]
    ce, pe = le.series_parts(highs, lows, closes, 1), le.series_parts(highs, lows, closes, -1)
    assert ce["adx"] and ce["ema"] and ce["breakout"] and ce["supertrend"]
    assert not (pe["adx"] or pe["ema"] or pe["breakout"] or pe["supertrend"])


def test_the_next_day_triggers_on_the_first_5_minute_close_beyond_the_level():
    start = datetime(2026, 11, 9, 9, 15, tzinfo=IST)
    minute = [Bar(start + timedelta(minutes=i), 100, 101, 99, 100 + (3 if i >= 10 else 0), 1) for i in range(30)]
    got = le.next_day(minute, 102.0, 1, 5)
    assert got["triggered"] and got["trigger_at"].startswith("2026-11-09T09:25") and got["move_pct"] == 0.0
    assert le.next_day(minute, 104.0, 1, 5)["triggered"] is False
    assert le.next_day([], 104.0, 1, 5)["triggered"] is None


def _r(symbol, order, score, agree, fit, regime="uptrend", side="CE", trig=True, move=0.5):
    return {"symbol": symbol, "order": order, "score": score, "d_agree": agree, "regime_fit": fit, "regime": regime,
            "side": side, "triggered": trig, "move_pct": move if trig else None}


def test_the_proposed_order_adds_agreement_and_regime_fit_and_the_cut_keeps_names_together():
    rows = [_r("A", 1, 10, 0, False), _r("A", 2, 10, 0, False, side="PE"), _r("B", 3, 9, 4, True)]
    assert [r["symbol"] for r in le.new_order(rows)][0] == "B"          # 9 + 4 + 1 beats 10 + 0 - 1
    assert [r["symbol"] for r in le.top(rows, 1)] == ["A", "A"]          # both sides of the first name
    s = le.outcome(rows + [_r("C", 4, 1, 0, False, trig=False), _r("D", 5, 1, 0, False, move=-1.0)])
    assert s["sides"] == 5 and s["triggered"] == 4 and s["trig_share"] == 0.8 and s["with"] == 0.75
