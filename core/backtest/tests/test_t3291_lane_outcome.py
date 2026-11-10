"""T-3291: the replay judge's per-alert outcome (backtest.sandbox.lane_outcome): T1 before the stop, the stop first on a
bar touching both, a time exit at the plan exit, no bars; R and the after-cost result per 1 lot; before vs after joined on
the trigger id. SYNTHETIC candles. Fails on the code before T-3291 (lane_check had no per-alert outcome)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backtest.sandbox import lane_outcome as lo
from ideas.candles import Candle
from option_charges import load_costs

START = datetime(2026, 10, 23, 4, 0, tzinfo=timezone.utc)   # 09:30 IST


def _bars(*hl_close) -> list[Candle]:
    return [Candle(START + timedelta(minutes=i), START + timedelta(minutes=i + 1), c, h, low, c, 10, True, "1m")
            for i, (h, low, c) in enumerate(hl_close)]


def test_t1_before_the_stop_the_stop_first_on_a_bar_touching_both_and_a_time_exit():
    assert lo.walk(100, 90, 120, _bars((105, 95, 100), (121, 99, 118)), START, None)["result"] == lo.T1
    both = lo.walk(100, 90, 120, _bars((125, 85, 100)), START, None)
    assert both["result"] == lo.STOP and both["exit"] == 90
    timed = lo.walk(100, 90, 120, _bars((105, 95, 101), (106, 96, 104), (130, 80, 99)), START,
                    START + timedelta(minutes=2))                               # the plan exit cuts the third bar
    assert timed["result"] == lo.TIME and timed["exit"] == 104
    assert lo.walk(100, 90, 120, _bars((105, 95, 100)), START + timedelta(minutes=5), None)["result"] == lo.NO_BARS


def test_r_and_the_after_cost_result_per_lot():
    won = lo.score({"entry": 100.0, "stop": 90.0, "contract": "X26OCT100CE"}, {"result": lo.T1, "exit": 120.0}, 50,
                   load_costs())
    assert won["r"] == 2.0 and 0 < won["net_per_lot"] < 1000.0          # 20 x 50 = 1000 before charges
    assert lo.score({"entry": 100.0, "stop": 90.0}, {"result": lo.NO_BARS, "exit": None}, 50, {})["r"] is None


def test_a_bar_touching_both_is_flagged_and_priced_target_first_too():
    both = lo.walk(100, 90, 120, _bars((125, 85, 100)), START, None)
    assert both["ambiguous"] is True and both["result"] == lo.STOP          # the rule in force: stop first
    assert lo.walk(100, 90, 120, _bars((119, 85, 100)), START, None)["ambiguous"] is False
    scored = lo.score({"entry": 100.0, "stop": 90.0, "contract": "X26OCT100CE"}, {**both, "target": 120.0}, 50,
                      load_costs())
    assert scored["net_per_lot"] < 0 < scored["net_target_first"]
    plain = lo.score({"entry": 100.0, "stop": 90.0, "contract": "X26OCT100CE"},
                     {"result": lo.T1, "exit": 120.0, "ambiguous": False, "target": 120.0}, 50, load_costs())
    assert plain["net_target_first"] == plain["net_per_lot"]


def test_before_and_after_are_joined_on_the_trigger_id_and_good_drops_are_counted():
    def row(tid, result, r, net):
        return {"trigger_id": tid, "result": result, "r": r, "net_per_lot": net}
    before = [row("a", lo.T1, 1.0, 500.0), row("b", lo.STOP, -1.0, -600.0), row("c", lo.TIME, 0.2, 50.0)]
    after = [row("a", lo.T1, 1.0, 500.0)]
    got = lo.compare(before, after)
    assert got["before"]["alerts"] == 3 and got["after"]["win_rate"] == 1.0
    assert got["dropped"] == 2 and got["dropped_good"] == 1 and got["new_in_after"] == 0
