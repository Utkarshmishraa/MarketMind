"""T-2648 research strategy library on fixed synthetic bars (no network, no cache). Pins: the 14 trials are exactly the
pre-registration's list and every one is registered; decisions use only bars up to the decision session (later bars
never change a side or a rank); TSMOM takes the sign of the 12-month return at month ends; the Moreira-Muir take / skip
keeps a decision only when its variance is <= the median of EARLIER decisions and fails closed without 12 of them;
BLL's channel needs a close beyond the previous n closes; cross-sectional ranks buy the top and sell the bottom share
(reversal flips them) and skip the formation week; the 52-week ratio uses the 252-bar high; a decision enters at the
next session's open through the one matrix walk with no target and the clipped stop; intraday momentum trades the
first half-hour's sign from the last entry bar to the plan exit; a spent or premature holdout is refused."""
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

from backtest import trial_ledger
from backtest.tests.test_t2737_owner_pattern_study import DAYS, FLAT, RISE, TIMES, FakePricer, session
from backtest.tools import strategy_library_study as sl
from backtest.tools import strategy_matrix_study as sm

P = sm.load_prereg()["params"]


def daily(closes, highs=None, start=date(2020, 1, 1)):
    highs = highs or closes
    return sl.Daily([SimpleNamespace(session=start + timedelta(days=i), close=c, high=h)
                     for i, (c, h) in enumerate(zip(closes, highs))])


def iso(start, i):
    return (start + timedelta(days=i)).isoformat()


def test_the_trials_are_the_preregistered_list_and_all_registered(tmp_path):
    pre = sl.load_prereg()
    assert sl.trial_names() == pre["trials"]["list"] and len(sl.trial_names()) == pre["trials"]["total"] == 14
    assert set(sl.PLAN) == set(pre["candidates"])
    rows = trial_ledger.study_rows("T-2648", "backtest.tools.strategy_library_study", ["MODELLED"], "2026-11-06", "v",
                                   sl.FAMILY)
    assert [r["variant"] for r in rows] == sl.trial_names()
    assert trial_ledger.register(rows, tmp_path / "t.jsonl") == 14 and trial_ledger.register(rows, tmp_path / "t.jsonl") == 0


def test_month_and_week_ends():
    s = ["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-29", "2024-03-04"]
    assert sl.month_ends(s) == ["2024-01-31", "2024-02-29", "2024-03-04"]
    assert sl.week_ends(["2024-01-01", "2024-01-05", "2024-01-08"]) == ["2024-01-05", "2024-01-08"]


def test_tsmom_is_the_sign_of_the_12_month_return_and_ignores_later_bars():
    start = date(2020, 1, 1)
    up = [100 + 0.1 * i for i in range(300)]
    d = daily(up)
    s = iso(start, 260)
    assert sl.index_sides("TSMOM12", d, [s]) == {s: 1}
    later = daily(up[:261] + [1.0] * 39)                       # a crash AFTER the decision changes nothing
    assert sl.index_sides("TSMOM12", later, [s]) == {s: 1}
    assert sl.index_sides("TSMOM12", d, [iso(start, 100)]) == {}       # < 252 bars of history: no trade
    down = daily([200 - 0.1 * i for i in range(300)])
    assert sl.index_sides("TSMOM12", down, [s]) == {s: -1}


def test_vol_managed_keeps_low_variance_decisions_and_fails_closed_without_history():
    var = {f"d{i:02d}": float(v) for i, v in enumerate([5] * 12 + [4, 6, 5])}
    keep = sl.vol_keep(list(var), var.get)
    assert "d12" in keep and "d13" not in keep and "d14" in keep     # <= median of EARLIER decisions only
    assert not any(f"d{i:02d}" in keep for i in range(12))           # fewer than 12 earlier: skipped
    start = date(2020, 1, 1)
    d = daily([100 + 0.1 * i for i in range(300)])
    s = iso(start, 260)
    assert sl.index_sides("TSMOM12|VOLMANAGED", d, [s], keep_vol=set()) == {}
    assert sl.index_sides("TSMOM12|VOLMANAGED", d, [s], keep_vol={s}) == {s: 1}


def test_bll_channel_needs_a_close_beyond_the_previous_n_closes():
    d = daily([100.0] * 60 + [101.0, 99.0, 100.0])
    start = date(2020, 1, 1)
    assert d.channel(iso(start, 60), 50) == 1 and d.channel(iso(start, 61), 50) == -1
    assert d.channel(iso(start, 62), 50) == 0 and d.channel(iso(start, 30), 50) == 0     # inside / too little history
    assert sl.index_sides("TRB50", d, [iso(start, 60), iso(start, 62)]) == {iso(start, 60): 1}


def test_cross_sectional_ranks_top_and_bottom_share_reversal_flips():
    scores = {f"S{i}": float(i) for i in range(10)}
    assert sl.ranked_picks(scores, 0.10) == {"S0": -1, "S9": 1}
    assert sl.ranked_picks(scores, 0.10, reverse=True) == {"S0": 1, "S9": -1}
    assert sl.ranked_picks(scores, 0.30) == {"S0": -1, "S1": -1, "S2": -1, "S7": 1, "S8": 1, "S9": 1}
    assert sl.ranked_picks({"A": 1.0}, 0.10) == {}


def test_xsmom_skips_the_formation_week_and_high52_uses_the_252_bar_high():
    start = date(2020, 1, 1)
    base = [100.0] * 140
    jump = base[:-3] + [200.0] * 3                              # a move inside the skipped week only
    d1, d2 = daily(base), daily(jump)
    s = iso(start, 139)
    assert d2.ret(s, sl.XS_FORM, sl.XS_SKIP) == pytest.approx(0.0) and d1.ret(s, 126, 5) == pytest.approx(0.0)
    h = daily([100.0] * 260, highs=[100.0] * 5 + [150.0] + [100.0] * 254)
    assert h.high_ratio(iso(start, 259)) == pytest.approx(1.0)        # the 150 high is older than 252 bars
    assert h.high_ratio(iso(start, 255)) == pytest.approx(100 / 150)
    dailies = {f"S{i}": daily([100.0 + i * k * 0.01 for k in range(140)]) for i in range(10)}
    picks = sl.stock_picks("XSMOM6", dailies, [s])
    assert picks["S9"] == {s: 1} and picks["S0"] == {s: -1} and "S5" not in picks
    rev = sl.stock_picks("STREV1W", dailies, [s])
    assert rev["S9"] == {s: -1} and rev["S0"] == {s: 1}


def build(paths, bases=None):
    bases = bases or [100.0] * len(paths)
    bars = [b for day, f, base in zip(DAYS, paths, bases) for b in session(day, f, base)]
    return sm.build_data(bars, {x.isoformat() for x in DAYS[:len(paths)]}, 60)


def test_a_decision_enters_at_the_next_open_through_the_walk_with_no_target():
    d = build([FLAT, RISE, FLAT, FLAT, FLAT, FLAT, FLAT, FLAT], [100.0, 103.0] + [110.5] * 6)
    (sig,) = sl.session_signals(d, {DAYS[0].isoformat(): 1})
    assert sig.i == d.last[0] and sig.side == 1 and sig.target is False
    rows = sl.rows_for(d, "STREV1W", [sig], P, TIMES, FakePricer())
    (row,) = rows
    assert row["entry_at"] == d.ts[d.first[1]].isoformat()           # the next session's first open
    assert row["outcome"] == "TIME" and row["underlying_r"] > 2.0     # held 5 sessions, no 2 R target cut it short
    assert row["exit_at"].startswith(DAYS[5].isoformat())       # entry session + 4 more
    assert sl.session_signals(d, {DAYS[7].isoformat(): 1}) == []      # no next session: no trade


def test_intraday_momentum_trades_the_first_half_hour_sign_into_the_plan_exit():
    d = build([FLAT, RISE, lambda k: -0.1 * k])
    sigs = sl.intraday_mom_signals(d, TIMES["until"])
    assert [(d.sess[s.i], s.side) for s in sigs] == [(1, 1), (2, -1)]
    assert all(d.close_time(s.i) == TIMES["until"] for s in sigs)
    rows = sl.rows_for(d, "INTRADAY_MOM", sigs, P, TIMES, FakePricer())
    assert rows and all(r["exit_at"].endswith("15:15:00+05:30") or r["outcome"] == "STOP" for r in rows)


def test_a_spent_or_premature_holdout_is_refused(tmp_path, monkeypatch):
    from backtest.core import holdout_once
    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setattr(holdout_once, "LEDGER", ledger)
    monkeypatch.setattr(sl.sm, "load_prereg", lambda: {"params": P, "data": {"min_session_bars": 60}})
    assert sl.run(tmp_path, holdout=True)["status"] == "REFUSED_NO_DEVELOPMENT_REPORT"
    holdout_once.marker(sl.PREREG, tmp_path, ledger).write_text("{}")
    assert sl.run(tmp_path, holdout=True)["status"] == "REFUSED_SPENT_HOLDOUT"
