"""T-1034 (owner 18 Oct, approve-to-track O-2): an engine signal family is trackable only with 20+ recorded results, a
measured backtest verdict and the owner's switch (default off). Read side only: the Observed board shows the numbers
and what is missing; ``approvable`` stays False. Before this the board had a fixed "not trackable" label and no
readiness numbers at all. SIMULATED, no Kite."""
from __future__ import annotations

import asyncio
from datetime import timedelta

from orchestrator import observed_signals as ob
from orchestrator.tests.test_t333_observed_signals import OPEN_AT, Feed, add, live, no_memo, service  # noqa: F401

F = ob.FAMILY


def _outcomes(n: int, hits: int) -> list[dict]:
    return [{"signal_id": f"s{i}", "status": "COMPLETE", "hit_1r": int(i < hits), "first_event": "R1" if i < hits else "STOP",
             "r_at_1r": 1.0 if i < hits else -1.0} for i in range(n)]


def test_all_three_conditions_are_needed():
    fam = {f"s{i}": F for i in range(25)}
    few = ob.readiness(_outcomes(19, 10), fam, {F: "MEASURED_ABOVE_CHANCE"}, {F: True})[F]
    assert few["trackable"] is False and few["results"] == 19 and few["missing"] == ["needs 20 recorded results (has 19)"]
    unproven = ob.readiness(_outcomes(25, 15), fam, {F: "UNPROVEN"}, {F: True})[F]
    assert unproven["trackable"] is False and "no measured backtest verdict" in unproven["missing"][0]
    off = ob.readiness(_outcomes(25, 15), fam, {F: "MEASURED_ABOVE_CHANCE"}, {})[F]
    assert off["trackable"] is False and off["missing"] == [f"owner switch off ({ob.SWITCH_SOURCE})"]
    ready = ob.readiness(_outcomes(25, 15), fam, {F: "MEASURED_ABOVE_CHANCE"}, {F: True})[F]
    assert (ready["trackable"], ready["results"], ready["hit_rate"], ready["missing"]) == (True, 25, 0.6, [])


def test_outcomes_count_per_family_and_unknown_signals_fall_to_the_engine_family():
    fam = {"s0": "OTHER_FAMILY"}
    out = ob.readiness(_outcomes(3, 1), fam, {}, {"OTHER_FAMILY": False})
    assert (out["OTHER_FAMILY"]["results"], out[F]["results"]) == (1, 2)


def test_the_owner_switch_is_off_by_default_and_only_a_literal_true_counts():
    assert ob.owner_switches() == ({}, None)   # the committed ideas.yaml: every family off
    link = {"monitoring": {"link": {"engine_families_trackable": {"A": True, "B": "yes", "C": 1}}}}
    assert ob.owner_switches(link) == ({"A": True, "B": False, "C": False}, None)
    switches, error = ob.owner_switches({"monitoring": {"link": {"engine_families_trackable": ["A"]}}})
    assert switches == {} and "must be a mapping" in error


def test_the_board_shows_readiness_and_nothing_becomes_approvable(live):  # noqa: F811
    add(live, "o0000001")
    view = asyncio.run(service(live, Feed(OPEN_AT + timedelta(minutes=30))).view())
    fam = view["readiness"]["families"][F]
    assert fam["trackable"] is False and fam["owner_switch"] is False and fam["family_status"] == "UNPROVEN"
    assert view["readiness"]["min_results"] == 20
    assert view["approvable"] is False
    assert [(s["trackable"], s["approvable"]) for s in view["signals"]] == [(False, False)]
