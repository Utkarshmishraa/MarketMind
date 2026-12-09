"""EMA 9/20 vs 9/21 study (owner 4 Nov 2026): the study's own pieces on fixed data. The signal engine is the existing
user-strategy replay (strategy_lab.user_replay); these tests pin what the study adds: identical rules per variant,
complete 15-minute bars only, the exit time and excursions of the walk, and the metric formulas."""
from datetime import date, datetime, time, timedelta

import pytest

from backtest.tools import ema_cross_study as study
from shared.session import IST
from shared.contracts.bar import Bar
from strategy_lab.user_replay import Candle, _walk


def at(hh, mm, day=date(2026, 10, 6)):
    return datetime.combine(day, time(hh, mm), IST)


def test_every_variant_has_the_same_stop_target_and_exit():
    specs = [study.spec_for("NIFTY 50", "5m", side, slow, flt) for side in ("CE", "PE") for slow in (20, 21)
             for flt in ("NONE", "TREND", "MOMENTUM")]
    assert {(s.stop_atr, s.target_r, s.entry_from, s.entry_until, s.exit_by) for s in specs} == {
        (1.0, 2.0, "09:20", "14:45", "15:30")}
    assert len(study.VARIANTS) == 64 and study.VARIANTS[0].endswith("|NONE")
    base = study.spec_for("NIFTY BANK", "15m", "PE", 21, "NONE")
    assert len(base.conditions) == 1 and base.conditions[0].op == "crosses_below"
    assert base.conditions[0].right.length == 21


def test_a_15_minute_bar_needs_its_three_5_minute_bars():
    bars = [Bar(at(9, 15 + 5 * k), 100 + k, 101 + k, 99 + k, 100.5 + k, 0) for k in range(6)]   # 09:15..09:40
    out = study.candles(bars[:5], "15m")          # the 09:30 bucket has only 09:30 and 09:35
    assert [c.ts_open for c in out] == [at(9, 15)]
    full = study.candles(bars, "15m")
    assert [c.ts_open for c in full] == [at(9, 15), at(9, 30)]
    assert full[1].o == 103 and full[1].h == 106 and full[1].l == 102 and full[1].c == 105.5


def test_the_walk_records_its_exit_time_and_excursions():
    step = timedelta(minutes=5)
    bars = [Candle(at(10, 0), 100, 101, 99, 100, 0), Candle(at(10, 5), 100, 103, 99.5, 102, 0),
            Candle(at(10, 10), 102, 110, 101, 109, 0)]
    t = _walk(bars, 0, date(2026, 10, 6), 4.0, 2.0, True, time(15, 15), step)
    assert t.outcome == "TARGET" and t.exit_at == at(10, 15).isoformat() and t.mfe_r == 2.0
    assert t.mae_r == pytest.approx(0.25)
    stop = [Candle(at(10, 0), 100, 101, 95, 96, 0)]
    t = _walk(stop, 0, date(2026, 10, 6), 4.0, 2.0, True, time(15, 15), step)
    assert t.outcome == "STOP" and t.mae_r == 1.0 and t.exit_at == at(10, 5).isoformat()


def _row(day, r, rupees, cost=50.0):
    return {"session": day, "entry_at": f"{day}T10:00:00+05:30", "exit_at": f"{day}T11:00:00+05:30",
            "net_r": r, "net_rupees": rupees, "cost_rupees": cost, "cost_r": 0.1, "mfe_r": 1.0, "mae_r": 0.5,
            "underlying_r": r, "outcome": "TARGET" if r > 0 else "STOP"}


def test_metrics_formulas():
    rows = [_row("2020-01-01", 1.5, 300), _row("2020-01-02", -1.0, -200), _row("2020-01-03", -1.0, -200),
            _row("2020-01-06", 1.5, 300)]
    m = study.metrics(rows)
    assert m["trades"] == 4 and m["win_rate"] == 0.5
    assert m["breakeven_win_rate"] == pytest.approx(1.0 / 2.5)       # avg loss / (avg win + avg loss)
    assert m["profit_factor"] == pytest.approx(600 / 400)
    assert m["max_drawdown_rupees"] == 400 and m["longest_losing_streak"] == 2
    assert m["holding_minutes_median"] == 60 and m["mean_net_r"] == 0.25
