"""T-4333 (owner 21 Nov 2026): "pre-register neighbour readings for MY_LATE_DAY_INDEX_CALLS so the library can grade it".

Root cause of its NO EDGE grade (the only line of the library that passes the whole-search correction, development t 6.3): it declared ONE
reading, and the library's SMALL EDGE needs "most neighbour readings above zero", which no neighbours can never meet. Now the row carries four
pre-registered neighbours (one setting moved each). Pins: the neighbours are exactly the four fixed ones; the primary reading is byte for byte the
generic detector's; each neighbour moves exactly one thing and never touches the live file; the forward run reads the primary only; the row
stays a live-alert row (forward charged as the option alerted); and the library's tier rule can now reach SMALL EDGE on the same figures, and
still refuses it when the neighbours are not positive.
"""
from __future__ import annotations

import pytest

from backtest import research_rules as rr
from backtest.tests.test_t3244_my_strategy_rules import UP, _with
from backtest.tools import my_late_day_rule as late, my_strategy_rules as msr

KEY = "late-day-index-calls"


def _all(inp: rr.RuleInput) -> rr.RuleInput:
    """The development input: every reading wanted (the test fixtures are built for the primary only)."""
    return rr.RuleInput(inp.symbol, inp.daily, inp.intraday, inp.bar_minutes, inp.first_signal, "all", inp.params, None)


def _row() -> dict:
    return next(r for r in rr.load_registry()["rules"] if r["name"] == "MY_LATE_DAY_INDEX_CALLS")


def test_the_row_declares_the_primary_and_exactly_the_four_pre_registered_neighbours():
    row = _row()
    assert row["detector"] == "backtest.tools.my_late_day_rule:research_rule"
    tries = rr.declared_tries(row)
    assert tries == [("signal", "primary"), ("signal", "window_from_225"), ("signal", "window_from_285"), ("signal", "dema_8_18"), ("signal", "dema_10_22")]
    assert set(late.NEIGHBOURS) == {"window_from_225", "window_from_285", "dema_8_18", "dema_10_22"}
    assert str(row["registered"]) == "2026-11-08", "the forward record keeps accruing from its original registration day"
    assert rr.live_alert_row(row), "still a live My strategy row: its forward record is charged as the option alerted"
    rr.check_row(row)


def test_every_neighbour_moves_exactly_one_thing_and_leaves_the_live_file_alone():
    _, live = msr.strategy_of(KEY)
    before = repr(live.config)
    base_from = live.config["extras"]["time_window"]["from_minutes_after_open"]
    assert base_from == 255 and live.config["ema"]["fast"] == 9 and live.config["ema"]["slow"] == 20
    early = late.moved(live, *late.NEIGHBOURS["window_from_225"])
    assert early.config["extras"]["time_window"] == {**live.config["extras"]["time_window"], "from_minutes_after_open": 225}
    assert early.config["ema"] == live.config["ema"]
    pair = late.moved(live, *late.NEIGHBOURS["dema_8_18"])
    assert (pair.config["ema"]["fast"], pair.config["ema"]["slow"]) == (8, 18)
    assert pair.config["ema"]["average"] == live.config["ema"]["average"] and pair.config["extras"] == live.config["extras"]
    assert repr(live.config) == before, "the live setup is never changed"


def test_the_primary_reading_is_the_generic_detectors_figure_byte_for_byte():
    inp = _all(_with(UP, KEY))
    generic = msr.research_rule(inp)
    mine = late.research_rule(inp)
    primary = [e for e in mine if e["reading"] == rr.PRIMARY]
    assert primary == generic and primary, "the live setup's own events are unchanged: its figure and its forward record stay"
    assert {e["reading"] for e in mine} <= {rr.PRIMARY, *late.NEIGHBOURS}


def test_a_neighbour_changes_the_signals_it_should_and_each_event_names_its_reading():
    inp = _all(_with(UP, KEY))
    mine = late.research_rule(inp)
    by = {r: [e for e in mine if e["reading"] == r] for r in (rr.PRIMARY, *late.NEIGHBOURS)}
    assert by["window_from_225"], "an earlier window finds late-day signals in a rising market"
    assert all(e["line"] == "signal" and e["side"] == 1 for e in mine)
    # an event of the earlier window may fire earlier than the live window allows: its entry price differs from some primary entries
    assert {e["entry_price"] for e in by["window_from_225"]} != {e["entry_price"] for e in by[rr.PRIMARY]} or len(by["window_from_225"]) != len(by[rr.PRIMARY])


def test_the_forward_run_reads_the_primary_only():
    inp = _with(UP, KEY)
    forward = rr.RuleInput(inp.symbol, inp.daily, inp.intraday, inp.bar_minutes, inp.first_signal, "primary", inp.params, None)
    got = late.research_rule(forward)
    assert got and {e["reading"] for e in got} == {rr.PRIMARY}


def test_the_library_can_now_grade_it_a_small_edge_and_still_refuses_it_when_the_neighbours_fail():
    """The tier rule on the stored figures of the line (n 2,162, mean +0.176 %, t 6.3, both halves positive, BH q 0): with no neighbour it is NO
    EDGE ("not most neighbours>0"); with three of four neighbours positive it is SMALL EDGE; with one of four it is NO EDGE again."""
    half = {"n": 1000, "mean": 0.17}
    line = {"all": {"n": 2162, "mean": 0.176, "t": 6.3}, "halves": {"first": half, "second": half}}
    up, down = {"n": 900, "mean": 0.1}, {"n": 900, "mean": -0.02}
    none = rr.tier_of(line, [], 1.0, 0.0, None)
    assert none["tier"] == rr.NO_EDGE and "not most neighbours>0" in none["reasons"]
    good = rr.tier_of(line, [up, up, up, down], 1.0, 0.0, None)
    assert good["tier"] == rr.SMALL_EDGE and good["neighbours_positive"] == "3/4"
    bad = rr.tier_of(line, [up, down, down, down], 1.0, 0.0, None)
    assert bad["tier"] == rr.NO_EDGE and "not most neighbours>0" in bad["reasons"]
    assert rr.tier_of(line, [up, up, up, up], 1.0, 0.0, None)["tier"] == rr.SMALL_EDGE   # PROVEN still needs the deflated Sharpe and a year forward
