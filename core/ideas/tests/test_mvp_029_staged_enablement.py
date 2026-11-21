"""MVP 029 (owner 11 Nov 2026): staged enablement. Each scenario is switched on or off in config alone (its ``enabled``
flag under option_lane.scenarios.entries of config/ideas.yaml): no code change, nothing the collector reads.

* the flag alone decides whether a scenario runs (Book.rules / Book.unavailable), and flipping it changes no config
  hash (its own included, for rules, B1 / R and T1 alike: the hash is the content only; the flag and the maturity are
  recorded apart), no other scenario and not the frozen baseline;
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
from shared.contracts.ideas_params import load_params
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
    owner_on = ("S1", "S2A", "S3")   # owner 16 Nov 2026: the put scenarios switched on
    paper_on = ("B2", "B3", "S2B", "R1", "R2", "R3")   # T-4333 (owner 21 Nov 2026): the off scenarios on as PAPER ONLY (family_standing.yaml); T1 stays off
    owner_on = (*owner_on, *paper_on)
    assert all(book.scenarios[sid].enabled is (sid in owner_on) for sid in NEW)
    for sid in NEW:
        on = registry.load(_switched(**{**{s: False for s in owner_on}, sid: True}))
        assert on.scenarios[sid].enabled is True
        if on.scenarios[sid].engine == registry.RULE:
            assert [s.scenario_id for s in on.rules()] == [sid]          # the flag alone makes it run
        assert on.unavailable() == []
        # the switch moves no config hash, its own included: the hash is the rule's content only
        assert {k: s.config_hash for k, s in on.scenarios.items()} == {k: s.config_hash for k, s in book.scenarios.items()}
        assert on.baseline == book.baseline and on.baseline["matches"]
    every = registry.load(_switched(**{sid: True for sid in NEW}))
    assert {s.scenario_id for s in every.rules()} == {sid for sid in NEW if sid != "T1"}
    again = registry.load(_switched(**{sid: (sid in owner_on) for sid in NEW}))
    assert [s.scenario_id for s in again.rules()] == ["S1", "S3", "B2", "S2B", "B3", "R2", "R1", "R3", "S2A"] and again.scenarios == book.scenarios


def test_every_scenario_switched_on_beyond_the_owners_put_scenarios_is_paper_only_and_t1_stays_off():
    """T-4333: B2, S2B, B3, R1, R2 and R3 run only as paper (recorded, scored, never alerted): each one's family is on the owner's paper-only list, so
    the switch in ideas.yaml and the list in family_standing.yaml cannot drift apart. T1 is a policy and is never switched on by this."""
    from ideas import family_standing
    book = registry.load(load_params())
    paper = family_standing.load().owner
    for sid in ("B2", "S2B", "B3", "R1", "R2", "R3"):
        assert book.scenarios[sid].enabled and f"SCENARIO_{sid}" in paper, sid
        assert paper[f"SCENARIO_{sid}"]["after"] <= "2026-11-22", "paper only from the first session after the change"
    assert book.scenarios["T1"].enabled is False
    live = {s.scenario_id for s in book.rules() if f"SCENARIO_{s.scenario_id}" not in paper}
    assert live == {"S1", "S2A", "S3"}, "the owner's put scenarios are the only live ones"


@pytest.mark.parametrize("sid", ("B1", "R", *NEW))
def test_the_switch_and_the_maturity_are_recorded_apart_and_never_change_the_hash(sid):
    book = registry.load(load_params())
    entry = load_params()["option_lane"]["scenarios"]["entries"][sid]
    for flag, maturity in ((True, "approved"), (False, "shadow-validated"), (not entry["enabled"], "experimental")):
        p = copy.deepcopy(load_params())
        p["option_lane"]["scenarios"]["entries"][sid].update(enabled=flag, maturity=maturity)
        s = registry.load(p).scenarios[sid]
        assert (s.enabled, s.maturity) == (flag, maturity)                       # recorded apart (facts, audit)
        assert s.config_hash == book.scenarios[sid].config_hash, (sid, flag, maturity)
        assert s.facts()["config_hash"] == s.config_hash and s.facts()["enabled"] is flag
    # the content still moves it: a changed value of the rule is a new hash
    p = copy.deepcopy(load_params())
    p["option_lane"]["scenarios"]["entries"][sid]["version"] = 2
    assert registry.load(p).scenarios[sid].config_hash != book.scenarios[sid].config_hash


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
