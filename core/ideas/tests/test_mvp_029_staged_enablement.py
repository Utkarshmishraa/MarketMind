"""MVP 029 (owner 11 Nov 2026): staged enablement. Each scenario is switched on or off in config alone (its ``enabled``
flag under option_lane.scenarios.entries of config/ideas.yaml): no code change, nothing the collector reads.

* the flag alone decides whether a scenario runs (Book.rules / Book.unavailable), and flipping it changes no config
  hash, no other scenario and not the frozen baseline;
* disabling (or enabling) any new scenario leaves the baseline lane's decisions exactly as they were (the runner's
  baseline pass, the same SIMULATED close of test_t3299_scenario_lane);
* the collector is unaffected: no collector module reads the options lane's settings and its image holds no ideas
  code (tests/ops/test_mvp_031_capture_isolation.py, a repository walk, so a guard).
Fails if a scenario's switch moved into code, if a switch changed a hash or the baseline, or if the collector started
reading the lane's settings. Fixed clock, SIMULATED bars and quotes.
"""
from __future__ import annotations

import copy

import pytest

from ideas.ideas.option_lane.scenarios import registry
from ideas.ideas.params import load_params
from ideas.ideas.store import IdeaStore
from ideas.tests.test_t3299_scenario_lane import _baseline, _five, judged  # noqa: F401 - the shared fixture

NEW = ("B2", "B3", "S1", "S2A", "S2B", "S3", "R1", "R2", "R3", "T1")


def _switched(**flags) -> dict:
    p = copy.deepcopy(load_params())
    for sid, on in flags.items():
        p["option_lane"]["scenarios"]["entries"][sid]["enabled"] = on
    return p


def test_the_live_config_has_every_new_scenario_off_and_each_switch_is_a_config_flag():
    book = registry.load(load_params())
    assert all(book.scenarios[sid].enabled is False for sid in NEW)
    for sid in NEW:
        on = registry.load(_switched(**{sid: True}))
        assert on.scenarios[sid].enabled is True
        if on.scenarios[sid].engine == registry.RULE:
            assert [s.scenario_id for s in on.rules()] == [sid]          # the flag alone makes it run
        assert on.unavailable() == []
        # the switch moves no OTHER scenario's hash, and a rule's own hash is its settings without the switch (the policy
        # T1, like B1 / R, hashes its whole entry, the flag included); the baseline stays the frozen one
        others = lambda b: {k: s.config_hash for k, s in b.scenarios.items() if k != sid}   # noqa: E731
        assert others(on) == others(book)
        if on.scenarios[sid].engine == registry.RULE:
            assert on.scenarios[sid].config_hash == book.scenarios[sid].config_hash
        assert on.baseline == book.baseline and on.baseline["matches"]
    every = registry.load(_switched(**{sid: True for sid in NEW}))
    assert {s.scenario_id for s in every.rules()} == {sid for sid in NEW if sid != "T1"}
    again = registry.load(_switched(**{sid: False for sid in NEW}))
    assert again.rules() == [] and again.scenarios == book.scenarios


@pytest.mark.parametrize("sid", NEW)
def test_switching_one_scenario_on_or_off_leaves_the_baseline_decisions_unchanged(tmp_path, judged, sid):  # noqa: F811
    def fresh(name):
        s = IdeaStore(tmp_path / f"{name}.sqlite3", "LIVE")
        s.initialize()
        return s
    live = _baseline(fresh("live"), load_params(), _five(4.0))
    assert live and live[0][4] == "ALERTED"                                     # the frozen uptrend alert
    assert _baseline(fresh("on"), _switched(**{sid: True}), _five(4.0)) == live
    assert _baseline(fresh("off"), _switched(**{sid: False}), _five(4.0)) == live
