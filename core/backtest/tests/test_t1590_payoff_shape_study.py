"""T-1590: the payoff-shape variants (stop distance, T1 distance, holding horizon) and the shared break-even win rate,
on SIMULATED candidates (no replay cache, no Kite). The study reports; it never changes a live rule."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from option_charges import load_costs
from backtest.tools import payoff_shape_study as ps
from backtest.tools import study_common
from backtest.tools import target_exit_study as tes

PARAMS = {**load_params()["option_levels"], "exits": load_params()["exits"], "ambiguous_bar_rule": load_params()["ambiguous_bar_rule"]}
COSTS = __import__('option_charges').costs_on_base(load_costs(), None)   # T-3132: arithmetic on a fixed percent, not about the measured table
CONTRACT = Contract("AXISBANK26OCT1240CE", 1, "AXISBANK", date(2026, 10, 27), 1240.0, "CE", 625)
DAY = date(2026, 10, 6)


def cand(closes: list[float]) -> tes.Candidate:
    start = datetime.combine(DAY, time(10, 1), IST)
    bars, prev = [], closes[0]
    for i, close in enumerate(closes):
        bars.append(Bar(start + timedelta(minutes=i), prev, max(prev, close), min(prev, close), close, 0))
        prev = close
    return tes.Candidate("REAL_OPTION", "AXISBANK", DAY, CONTRACT, 34.0, start - timedelta(minutes=11),
                         start - timedelta(minutes=1), 28.0, [36.0, 39.0, 42.0], 1245.0, 25.0, bars)


def run(name: str, c: tes.Candidate):
    return ps.variant_functions(PARAMS, COSTS)[name](c)


def test_stop_multiples_move_only_the_stop():
    c = cand([34, 33, 30.5, 30])                      # dips to 30: the 0.75x stop (29.5) holds, so no stop-out
    tight, wide = run("S1 stop 0.75x risk", c), run("S2 stop 1.25x risk", c)
    assert tight["t1_r"] == round(2 / 4.5, 3) and wide["t1_r"] == round(2 / 7.5, 3)
    assert run("B0 live rules", cand([34, 30, 27.5]))["reason"] != "SESSION_EXIT"     # 28 stop is hit
    assert run("S2 stop 1.25x risk", cand([34, 30, 27.5]))["reason"] == "SESSION_EXIT"  # 26.5 stop is not


def test_t1_raised_to_r_multiple():
    assert run("R2 T1 raised to 1.5R", cand([34, 35]))["t1_r"] >= 1.5
    assert run("R1 T1 raised to 1.0R", cand([34, 35]))["t1_r"] >= 1.0


def test_horizons_hold_to_t2_session_exit_and_time_stop():
    path = [34, 36.5, 39.5, 41] + [41] * 70           # T1, T2 by minute 2, then flat for over an hour
    assert run("H1 one target T2, static stop", cand(path))["net"] > 0
    session = run("H2 static stop or 15:15 exit", cand(path))
    assert session["reason"] == "SESSION_EXIT" and session["t1_r"] is None
    late = [34] * 65 + [45]                           # the jump comes after the 60-minute cap
    assert run("H3 live with a 60-minute time stop", cand(late))["reason"] == "SESSION_EXIT"
    assert run("H3 live with a 60-minute time stop", cand(late))["gross"] == 0.0


def test_breakeven_win_rate_from_mean_win_and_loss():
    rows = [{"session": "2026-10-06", "activated_at": f"t{i}", "net": n, "net_r": 0.0} for i, n in
            enumerate([700.0, 700.0, -1000.0])]
    s = study_common.summary(rows, {})
    assert s["mean_win"] == 700.0 and s["mean_loss"] == 1000.0
    assert s["breakeven_win"] == round(1000 / 1700, 3)          # 0.588: risk 1 to make 0.7 needs ~59 % wins
    assert study_common.summary(rows[:2], {})["breakeven_win"] is None   # no losses: undefined
