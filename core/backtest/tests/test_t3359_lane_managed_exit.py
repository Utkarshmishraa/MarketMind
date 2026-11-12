"""T-3359: the lane's exit (all out at T1, else held to the close) can now be judged against the pre-registered managed
exit (half at T1, stop to entry, trail, time stop) on the same alert and fills. Old code: only the all-out exit could be
simulated, so a long option's large winner was always cut at T1 and a dead position always held to the close.
Mocked 1-minute bars, fixed dates; no Kite, no store."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

from backtest.research import costs as rc
from backtest.research import execution as ex
from backtest.research import managed_exit as mx
from backtest.tools import lane_managed_exit_study as study

DAY = "2026-10-27"
START = datetime.fromisoformat(f"{DAY}T10:01:00+05:30")
COSTS = rc.dated(DAY)[0]
CELL = {"median": 0.5, "pct": 1.0, "p90": 2.0}
PREREG = study.load_prereg()


def bars(path):
    """``path``: (open, high, low, close) per minute from START."""
    return [SimpleNamespace(open_time=START + timedelta(minutes=i), open=o, high=h, low=lo, close=c)
            for i, (o, h, lo, c) in enumerate(path)]


def both(path, minutes=None):
    kw = dict(ask=100.0, stop=90.0, target=110.0, bars=bars(path), start=START,
              exit_at=START + timedelta(minutes=minutes or len(path)), lot=50.0, model=ex.MODELS["base"], cell=CELL,
              tick=0.05, costs=COSTS, symbol="X26NOV100CE")
    return ex.simulate(**kw), mx.simulate(rule=PREREG["rule"], **kw)


def test_the_preregistration_fixes_the_exit_and_the_pass_rule():
    assert PREREG["rule"] == mx.RULE == {"trail_r": 1.0, "time_stop_minutes": 60, "time_stop_r": 0.5}
    assert PREREG["first_forward"] == date(2026, 11, 13) and PREREG["min_t"] == 2.0 and PREREG["min_win_loss"] == 1.5


def test_a_runner_keeps_the_large_move_the_all_out_exit_cuts_at_t1():
    path = [(100, 112, 99, 111)] + [(115 + 5 * i, 120 + 5 * i, 114 + 5 * i, 119 + 5 * i) for i in range(5)] + [(130, 131, 120, 121)]
    lane, managed = both(path)
    assert lane["result"] == ex.TARGET and managed["result"] == mx.T1_RUNNER
    assert [leg["kind"] for leg in managed["legs"]] == ["T1", "TRAIL"]
    assert managed["net"] > lane["net"] > 0


def test_a_dead_position_is_cut_by_the_time_stop_not_held_to_the_close():
    path = [(100, 100.5, 99.5, 100)] * 60 + [(98, 98, 94, 95)] * 20
    lane, managed = both(path)
    assert lane["result"] == ex.TIME_NEG and managed["result"] == mx.TIME_STOP
    assert managed["legs"][0]["at"] == (START + timedelta(minutes=59)).isoformat()
    assert managed["net"] > lane["net"]


def test_a_stop_before_t1_is_the_same_loss_on_both():
    lane, managed = both([(100, 101, 89, 90), (90, 91, 88, 89)])
    assert lane["result"] == managed["result"] == ex.STOP
    assert abs(managed["net"] - lane["net"]) < 1.0


def test_missing_data_is_an_outcome_never_a_guess():
    out = mx.simulate(ask=100.0, stop=90.0, target=110.0, bars=[], start=START, exit_at=START + timedelta(minutes=5),
                      lot=50.0, model=ex.MODELS["stress"], cell=CELL, tick=0.05, costs=COSTS)
    assert out["result"] == ex.UNAVAILABLE and out["net"] is None


def _judged(day: str, lane: float, managed: float) -> dict:
    return {"session": day, "lane": {"stress": {"net": lane}}, "managed": {"stress": {"net": managed}}}


def test_the_forward_verdict_waits_for_its_sample_and_ignores_development_days():
    few = [_judged("2026-11-13", -100.0, 300.0)] * 5
    assert study.verdict(few, PREREG)["state"] == study.INSUFFICIENT
    days = [f"2026-11-{d:02d}" for d in (13, 16, 17, 18, 19, 20, 23, 24, 25, 26, 27)]
    good = [_judged(d, -100.0 + 10 * i, 500.0 + 15 * i + 20 * (j % 3)) for j, d in enumerate(days) for i in range(4)] + \
           [_judged(d, -200.0, -150.0) for d in days]
    assert study.verdict(good, PREREG)["state"] == study.PASS
    old = [_judged("2026-11-11", 9999.0, -9999.0)] * 50     # development days never count
    assert study.verdict(old + good, PREREG)["state"] == study.PASS
    worse = [_judged(d, 500.0 + 10 * i, 100.0 - 5 * i - 20 * (j % 3)) for j, d in enumerate(days) for i in range(4)]
    assert study.verdict(worse, PREREG)["state"] == study.FAIL
