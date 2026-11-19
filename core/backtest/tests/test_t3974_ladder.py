"""T-3974: the studied channel's exit ladder on our recorded entries (backtest.research.ladder). Mocked 1-minute bars,
fixed dates; no store, no Kite. The old code had no ladder exit at all: a stop to cost after T1 and a stop to T1 after T2
could not be tried, so these tests fail on it (the module does not exist)."""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backtest.research import costs as rc
from backtest.research import execution as ex
from backtest.research import ladder as lad

DAY = "2026-10-27"
START = datetime.fromisoformat(f"{DAY}T10:01:00+05:30")
COSTS = rc.dated(DAY)[0]
CELL = {"median": 0.5, "pct": 1.0, "p90": 2.0}
LOT = 50.0
MODEL = ex.MODELS["optimistic"]
H = ex.half_spread(CELL, MODEL)
SYMBOL = "X26NOV100CE"


def bars(*rows):
    """(open, high, low, close) per minute from START."""
    return [SimpleNamespace(open_time=START + timedelta(minutes=k), open=o, high=hi, low=lo, close=c)
            for k, (o, hi, lo, c) in enumerate(rows)]


def run(name, rows, ask=100.0, ticks_of=None, lot=LOT):
    return lad.simulate_ladder(ask=ask, ladder=lad.LADDERS[name], bars=bars(*rows), start=START,
                               exit_at=START + timedelta(minutes=len(rows)), lot=lot, model=MODEL, cell=CELL, tick=0.05,
                               costs=COSTS, symbol=SYMBOL, ticks_of=ticks_of)


FLAT = (100, 101, 99.5, 100)


def test_the_registered_ladders_are_the_observed_medians_and_both_after_t2_readings():
    assert set(lad.LADDERS) == {"STOCK_OPTION_RUNNER", "STOCK_OPTION_EXIT", "NIFTY_RUNNER", "NIFTY_EXIT"}
    s, n = lad.LADDERS["STOCK_OPTION_RUNNER"], lad.LADDERS["NIFTY_EXIT"]
    assert (s.stop_pct, s.t1_pct, s.t2_pct) == (0.30, 0.28, 0.56) and (n.stop_pct, n.t1_pct, n.t2_pct) == (0.16, 0.20, 0.35)
    assert lad.levels(100.0, s) == pytest.approx({"stop": 70.0, "t1": 128.0, "t2": 156.0})
    assert "UNCALIBRATED" in lad.LABEL and "SIMULATED" in lad.LABEL


def test_stop_moves_to_cost_after_t1_and_the_next_bar_touching_cost_exits_there():
    t = run("STOCK_OPTION_RUNNER", [FLAT, (101, 130, 100.5, 129), (100, 101, 99, 100)])
    assert t["rung"] == 1 and t["result"] == lad.TRAILED_STOP
    assert t["exit_fill"] == pytest.approx(100.0 * (1 - H), abs=1e-4)      # the cost stop (100), sold at the bid
    assert t["net"] < 0 and t["net"] > -0.01 * 100 * LOT * 2               # a small loss: the spread and the charges only


def test_a_stop_raised_by_a_rung_applies_from_the_next_bar_not_the_rung_bar():
    # the rung bar's own low (95) is below the cost stop (100): the order inside the bar is unknown, the stop is not yet raised
    t = run("STOCK_OPTION_RUNNER", [FLAT, (101, 130, 95, 129), (129, 130, 128, 129)])
    assert t["rung"] == 1 and t["result"] != lad.TRAILED_STOP and t["result"] == ex.TIME_POS


def test_after_t2_the_runner_stops_at_t1_and_the_exit_reading_sells_at_t2():
    rows = [FLAT, (101, 130, 100.5, 129), (129, 160, 128.5, 158), (150, 151, 120, 125)]
    runner = run("STOCK_OPTION_RUNNER", rows)
    assert runner["rung"] == 2 and runner["result"] == lad.TRAILED_STOP
    assert runner["exit_fill"] == pytest.approx(128.0 * (1 - H), abs=1e-4) and runner["net"] > 0   # the T1 stop, opened at 150
    sold = run("STOCK_OPTION_EXIT", rows)
    assert sold["result"] == ex.TARGET and sold["exit_fill"] == pytest.approx(156.0) and sold["exit_at"] == rows_time(2)
    assert sold["rung"] == 2 and sold["net"] > 0


def rows_time(k):
    return (START + timedelta(minutes=k)).isoformat()


def test_the_first_stop_is_a_stop_market_that_fills_below_it_on_a_gap():
    t = run("STOCK_OPTION_RUNNER", [FLAT, (60, 62, 58, 60)])
    assert t["result"] == ex.STOP and t["rung"] == 0 and t["gap"] is True
    assert t["exit_fill"] == pytest.approx(60 * (1 - H), abs=1e-4)          # the bar opened below the stop at 70
    assert t["net"] < 0 and t["r"] < -1.0                                      # worse than the planned loss: the gap cost


def test_a_touch_of_a_rung_is_not_a_fill_the_bid_must_trade_through_it():
    t = run("STOCK_OPTION_RUNNER", [FLAT, (101, 128.2, 100.5, 128)])           # high x (1 - h) = 127.56 < 128 + one tick
    assert t["rung"] == 0 and t["result"] in (ex.TIME_POS, ex.TIME_FLAT, ex.TIME_NEG)


def test_a_bar_touching_the_stop_and_t1_is_resolved_by_the_one_resolver_and_flagged():
    both = [FLAT, (100, 130, 69, 100)]
    default = run("STOCK_OPTION_RUNNER", both)
    assert default["result"] == ex.STOP and default["ambiguous"] is True        # config ambiguous_bar_rule: stop first
    up_first = run("STOCK_OPTION_RUNNER", both, ticks_of=lambda b: [(b.open_time, 129.0)] if b.high == 130 else None)
    assert up_first["rung"] >= 1 and up_first["ambiguous"] is False
    assert up_first["result"] != ex.STOP


def test_missing_data_is_its_own_outcome():
    assert run("NIFTY_RUNNER", [FLAT], lot=None)["result"] == ex.UNAVAILABLE
    none = lad.simulate_ladder(ask=100.0, ladder=lad.LADDERS["NIFTY_RUNNER"], bars=[], start=START, exit_at=START + timedelta(minutes=3),
                               lot=LOT, model=MODEL, cell=CELL, tick=0.05, costs=COSTS, symbol=SYMBOL)
    assert none["result"] == ex.UNAVAILABLE and "no bar" in none["reason"]
    no_cell = lad.simulate_ladder(ask=100.0, ladder=lad.LADDERS["NIFTY_RUNNER"], bars=bars(FLAT), start=START,
                                  exit_at=START + timedelta(minutes=1), lot=LOT, model=MODEL, cell=None, tick=0.05,
                                  costs=COSTS, symbol=SYMBOL)
    assert no_cell["result"] == ex.UNAVAILABLE and "spread" in no_cell["reason"]


def test_compare_judges_every_policy_on_the_same_entries_and_never_grades_proven():
    paths = {"up": [FLAT, (101, 130, 100.5, 129), (129, 160, 128.5, 158), (158, 160, 157, 158)],
             "dead": [FLAT, (101, 102, 69, 70)], "gone": []}

    def entry(i, kind):
        return {"session": DAY, "kind": kind, "i": i}

    def runner(e, policy):
        rows = paths[e["kind"]]
        if policy == "plan":
            return ex.simulate(ask=100.0, stop=90.0, target=110.0, bars=bars(*rows), start=START,
                               exit_at=START + timedelta(minutes=max(len(rows), 1)), lot=LOT, model=MODEL, cell=CELL,
                               tick=0.05, costs=COSTS, symbol=SYMBOL)
        return lad.simulate_ladder(ask=100.0, ladder=lad.LADDERS[policy], bars=bars(*rows), start=START,
                                   exit_at=START + timedelta(minutes=max(len(rows), 1)), lot=LOT, model=MODEL, cell=CELL,
                                   tick=0.05, costs=COSTS, symbol=SYMBOL)
    entries = [entry(0, "up"), entry(1, "dead"), entry(2, "gone")]
    got = lad.compare(entries, runner, [DAY], segment=lambda e: "stock option")
    seg = got["segments"]["stock option"]
    assert seg["entries"] == 3 and seg["judged_on_all"] == 2 and seg["dropped"] == 1   # the entry no policy could judge is dropped for all
    assert set(seg["policies"]) == {"plan", *lad.LADDERS}
    assert {p["summary"]["trades"] for p in seg["policies"].values()} == {2}
    assert all(p["grade"] == "NO EDGE" for p in seg["policies"].values())             # 2 trades: below the minimum, never a grade
    assert seg["policies"]["plan"]["rungs"] is None and seg["policies"]["STOCK_OPTION_EXIT"]["rungs"] == {1: 1, 2: 1}
    assert got["label"].startswith("SIMULATED / UNCALIBRATED")


def test_grade_is_never_proven_and_needs_a_positive_total_and_the_bootstrap():
    big = {"trades": 200, "total": 5000.0}
    assert lad.grade(big, {"p_positive": 0.99}) == "SMALL EDGE"
    assert lad.grade(big, {"p_positive": 0.80}) == "NO EDGE"
    assert lad.grade({"trades": 200, "total": -1.0}, {"p_positive": 0.99}) == "NO EDGE"
    assert lad.grade({"trades": 10, "total": 500.0}, {"p_positive": 0.99}) == "NO EDGE"
