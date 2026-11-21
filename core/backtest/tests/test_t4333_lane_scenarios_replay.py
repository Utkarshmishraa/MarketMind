"""T-4333 (owner 21 Nov 2026: "test all 7 switched-off lane scenarios on paper"): the replay of B2, S2B, B3, R1, R2, R3, each with and without the transition
policy T1 (a policy, never a line of its own), as one pre-registered row of the research rule library.

Pins: the row is the pre-registration (18 lines, 54 tries, NOT CERTIFIED, T1 never a line); the six scenarios and T1 are the live registry's entries and
none of them is switched on by the replay; the regime state read here equals the lane's own ``regime_state.environment`` on the same labels (every
sequence of three labels over six closes, and the unknown / uncertain cases); T1 widens a scenario only to the transitions its own allow list names;
R2's one-minute view equals the 5-minute candles' extremes; the walk handles a long.
"""
from __future__ import annotations

import itertools
from datetime import datetime, timedelta

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import bearish_lane_scenarios as bls
from backtest.tools import lane_scenarios_replay as lane
from ideas.ideas.option_lane import qualify
from ideas.ideas.option_lane.scenarios import regime_state
from shared.session import IST


def _row() -> dict:
    return next(r for r in rr.load_registry()["rules"] if r["name"] == "LANE_SCENARIOS_OFF_REPLAY")


def test_the_row_is_the_pre_registration_not_certified_with_54_tries_and_no_t1_line():
    row = _row()
    rr.check_row(row)
    assert row["status"] == "NOT CERTIFIED" and row["sides"] == "both" and row["universe"] == ["NIFTY", "BANKNIFTY"]
    tries = rr.declared_tries(row)
    assert len(tries) == 54 == len(set(tries)) and len(lane.LINES) == 18
    assert {s["scenario"] for s in lane.LINES.values()} == {"B2", "S2B", "B3", "R1", "R2", "R3"}, "T1 is a policy: never a line of its own"
    assert sum(1 for s in lane.LINES.values() if s["t1"]) == 9, "every setup is read both ways"
    assert str(row["registered"]) == "2026-11-21"


def test_the_scenarios_are_the_live_registry_entries_and_the_replay_switches_nothing_on():
    live = lane.live_scenarios()
    assert set(live) == {"B2", "S2B", "B3", "R1", "R2", "R3", "T1"}
    assert live["T1"].enabled is False, "T1 is a policy and stays off: the replay reads every setup with and without it, it never switches it on"
    assert {k: list(v) for k, v in live["T1"].settings["allow"].items()} == {"bullish_transition": ["B3", "R3"], "bearish_transition": ["S3", "R3"]}
    assert lane.readings(live["R1"]) == {rr.PRIMARY: 45, "time_exit=30": 30, "time_exit=120": 120}
    assert lane.readings(live["B2"]) == {rr.PRIMARY: 60, "time_exit=30": 30, "time_exit=120": 120}
    assert lane.version_of({}) == lane.version_of({})


LABELS = ("uptrend", "downtrend", "sideways", "unknown")


def test_the_state_read_here_is_the_lanes_own_on_the_same_labels(monkeypatch):
    cfg = {"lookback_bars": lane.LOOKBACK, "max_changes": lane.MAX_CHANGES}
    now = datetime(2026, 11, 18, 12, 0, tzinfo=IST)
    cases = [(a,) + b for a in LABELS for b in itertools.product(LABELS[:3], repeat=2)]   # current, then two earlier labels (the rest repeat the last)
    for case in cases:
        labels = [case[0], case[1]] + [case[2]] * (lane.LOOKBACK - 1)
        table = {now - k * regime_state.FIVE_MINUTES: labels[k] for k in range(lane.LOOKBACK + 1)}
        monkeypatch.setattr(qualify, "regime_of", lambda five, when, bars, t=table: (t[when], {}))
        assert lane.state_of(labels) == regime_state.environment([1], now, 260, cfg).state, labels


def test_t1_widens_a_scenario_only_to_the_transitions_it_names():
    live = lane.live_scenarios()
    t1 = live["T1"]
    b3, r3, b2, r1 = live["B3"], live["R3"], live["B2"], live["R1"]
    assert lane.allowed(b2, t1, "uptrend", False) and not lane.allowed(b2, t1, "downtrend", True)
    assert not lane.allowed(b3, t1, "bullish_transition", False) and lane.allowed(b3, t1, "bullish_transition", True)
    assert not lane.allowed(b3, t1, "bearish_transition", True), "T1 allows B3 in a bullish transition only"
    assert lane.allowed(r3, t1, "bearish_transition", True) and lane.allowed(r3, t1, "bullish_transition", True)
    assert not lane.allowed(r1, t1, "bullish_transition", True), "T1 does not name R1"
    for state in ("uncertain", "unknown"):
        assert not any(lane.allowed(s, t1, state, True) for s in (live[k] for k in lane.SCENARIOS)), "uncertain and unknown run nothing: fail closed"


def test_the_one_minute_view_of_r2_has_the_five_minute_candles_extremes():
    day = datetime(2026, 11, 18).date()
    opened = shared.session.fetch_start(day)
    cs = [bls.Candle(opened + timedelta(minutes=5 * i), 100 + i, 102 + i, 99 + i, 101 + i, 0.0) for i in range(3)]
    view = lane.LaneView("NIFTY", day, opened, cs, None, {})
    m = view.minutes
    assert len(m) == 15 and max(b.high for b in m[:5]) == 102 and min(b.low for b in m[5:10]) == 100
    assert m[7].ts == cs[1].at + timedelta(minutes=2), "the lane's rules read a 1-minute bar by ts"


def test_a_consolidation_breakout_is_a_setup_for_r2_on_the_research_view():
    """First run 21 Nov 2026: R2 gave no signal in 13 years because the research view's 1-minute bars had no ``ts`` (the rule failed as UNAVAILABLE).
    A flat base of 15 five-minute candles (0.08 % wide) and a close 0.2 % above it must qualify."""
    from datetime import date
    from shared.contracts.bar import Bar
    day = date(2024, 3, 5)
    opened = shared.session.fetch_start(day)
    flat = [(22000.0, 22009.0, 21991.0, 22000.0)] * 15
    brk = [(22000.0, 22060.0, 21999.0, 22050.0)]
    bars = [Bar(opened + timedelta(minutes=5 * i), o, h, lo, c, 0.0) for i, (o, h, lo, c) in enumerate(flat + brk + [(22050.0, 22055.0, 22040.0, 22045.0)] * 3)]
    inp = rr.RuleInput(symbol="NIFTY 50", daily=[], intraday={day: bars}, bar_minutes=5, readings="all", nifty={day: bars})
    got = lane.setups(inp, lane.live_scenarios(), lambda at, bars_: "RANGE")
    assert got["R2_CE"] and got["R2_CE"][0][2] == 15, "the 16th candle closed above the consolidation"
    assert got["R2_CE_WITH_T1"][0][2:4] == (15, 22050.0)


def test_the_shared_walk_handles_a_long():
    c = [bls.Candle(shared.session.fetch_start(datetime(2026, 11, 18).date()) + timedelta(minutes=5 * i), 100, 101, 99, 100, 0) for i in range(20)]
    assert bls.walk(c, 0, 100.0, 95.0, 60, 1) == (12, 100, "TIME")
    assert bls.walk(c, 0, 100.0, 99.5, 60, 1)[2] == "STOP"
    gap = c[:3] + [bls.Candle(c[3].at, 93, 94, 92, 93, 0)] + c[4:]
    assert bls.walk(gap, 0, 100.0, 95.0, 60, 1) == (3, 93, "STOP"), "a candle that opened beyond the stop exits at its open"
    assert bls.walk(c, 15, 100.0, 95.0, 60, 1) == (19, 100, "CLOSE")
    assert bls.walk(c, 0, 100.0, 105.0, 60) == (12, 100, "TIME"), "the short walk is unchanged"
