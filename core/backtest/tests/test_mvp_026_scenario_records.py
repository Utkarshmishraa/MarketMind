"""MM-MVP-026 (T-3299, owner MVP 11 Nov 2026): every option-lane scenario (option_lane.scenarios B1 .. T1) has a research
record per content config hash. Fails on the old code: backtest.research.registry had no sync_scenarios and no CLI, so
the registry held only the two seeded router records and no scenario hash resolved to any record.

* one write-once record per scenario hash; a second sync adds nothing; a changed hash is version 2 that supersedes 1;
* a maturity change alone (not part of the hash, MVP 029) adds no record; an invalid entry is never recorded;
* the nightly job's CLI: --facts file, no MM_RESEARCH_REGISTRY = nothing written (exit 0), unreadable facts = exit 2;
* end to end: the ideas lane's own facts (its CLI in a child process) give every configured scenario a record whose
  hash is the hash the lane stamps on an alert's audit.
Temporary registry folders only; no Kite, no order.
"""
from __future__ import annotations

import json

import pytest

from backtest.research import registry

AT = "2026-11-12T16:00:00+05:30"


def _facts(**over):
    rows = [{"id": "B1", "name": "Live uptrend rule", "engine": "baseline", "version": 1, "maturity": "approved",
             "config_hash": "aaaaaaaaaaa1", "enabled": True, "variant": None, "regimes": ["uptrend"], "problem": None},
            {"id": "B2", "name": "Pullback", "engine": "rule", "version": 1, "maturity": "experimental",
             "config_hash": "bbbbbbbbbbb1", "enabled": False, "variant": None, "regimes": ["uptrend"], "problem": None},
            {"id": "T1", "name": "Transitions", "engine": "policy", "version": 1, "maturity": "experimental",
             "config_hash": "ccccccccccc1", "enabled": False, "variant": None, "regimes": [], "problem": None}]
    for sid, changes in over.items():
        rows = [{**r, **changes} if r["id"] == sid else r for r in rows]
    return {"strategy_id": "nifty-options-lane", "baseline": {"strategy_id": "lane-regime-router",
                                                              "config_hash": "225165d800cb", "live_hash": "225165d800cb"},
            "scenarios": rows}


def test_one_record_per_scenario_hash_and_a_second_sync_adds_nothing(tmp_path):
    first = registry.sync_scenarios(_facts(), tmp_path, AT)
    assert len(first["added"]) == 3 and first["kept"] == [] and first["skipped"] == []
    rows = {r["id"]: r for r in registry.read("strategies", tmp_path)}
    assert set(rows) == {"lane-scenario-B1", "lane-scenario-B2", "lane-scenario-T1"}
    b1 = rows["lane-scenario-B1"]
    assert b1["config_hash"] == "aaaaaaaaaaa1" and b1["maturity"] == "APPROVED_LIVE" and b1["version"] == 1
    assert b1["supersedes"] is None and b1["parent"] == "nifty-options-lane" and b1["regime"] == "uptrend"
    assert rows["lane-scenario-B2"]["maturity"] == "EXPERIMENTAL"
    again = registry.sync_scenarios(_facts(), tmp_path, AT)
    assert again["added"] == [] and sorted(again["kept"]) == ["B1", "B2", "T1"]
    assert len(registry.read("strategies", tmp_path)) == 3


def test_a_changed_hash_is_a_new_version_that_supersedes_the_old(tmp_path):
    registry.sync_scenarios(_facts(), tmp_path, AT)
    out = registry.sync_scenarios(_facts(B2={"config_hash": "bbbbbbbbbbb2", "version": 2}), tmp_path,
                                  "2026-11-13T16:00:00+05:30")
    assert len(out["added"]) == 1
    b2 = [r for r in registry.read("strategies", tmp_path) if r["id"] == "lane-scenario-B2"]
    assert [r["version"] for r in b2] == [1, 2]
    assert b2[1]["supersedes"] == b2[0]["digest"] and b2[1]["config_hash"] == "bbbbbbbbbbb2"
    assert b2[0]["config_hash"] == "bbbbbbbbbbb1"   # the old record is still there, never rewritten


def test_a_maturity_change_alone_adds_no_record_and_an_invalid_entry_is_never_recorded(tmp_path):
    registry.sync_scenarios(_facts(), tmp_path, AT)
    out = registry.sync_scenarios(_facts(B2={"maturity": "shadow-validated"},
                                         T1={"config_hash": "ddddddddddd1", "problem": "T1: allows unknown scenarios"}),
                                  tmp_path, AT)
    assert out["added"] == [] and out["skipped"] == [{"id": "T1", "why": "invalid entry: T1: allows unknown scenarios"}]
    assert len(registry.read("strategies", tmp_path)) == 3


def test_the_nightly_cli(tmp_path, monkeypatch, capsys):
    facts = tmp_path / "facts.json"
    facts.write_text(json.dumps(_facts()), encoding="utf-8")
    monkeypatch.delenv("MM_RESEARCH_REGISTRY", raising=False)
    assert registry.main(["--sync-scenarios", "--facts", str(facts)]) == 0
    assert "not written" in capsys.readouterr().out
    reg = tmp_path / "registry"
    monkeypatch.setenv("MM_RESEARCH_REGISTRY", str(reg))
    assert registry.main(["--sync-scenarios", "--facts", str(facts)]) == 0
    assert "3 added" in capsys.readouterr().out
    assert len(registry.read("strategies", reg)) == 3
    assert registry.main(["--sync-scenarios", "--facts", str(tmp_path / "missing.json")]) == 2


def test_every_configured_scenario_resolves_to_a_record_with_the_lanes_own_hash(tmp_path):
    contract = registry.scenario_contract()          # the ideas lane's CLI, in a child process
    assert {"B1", "R", "T1"} <= {s["id"] for s in contract["scenarios"]}
    registry.sync_scenarios(contract, tmp_path, AT)
    recorded = {r["config_hash"] for r in registry.read("strategies", tmp_path)}
    # the hash an alert's audit carries (Scenario.facts()["config_hash"]) is the scenario registry's own
    from ideas.ideas.option_lane.scenarios import registry as lane_registry
    from shared.contracts.ideas_params import load_params
    book = lane_registry.load(load_params())
    expected = {s.config_hash for s in book.scenarios.values() if s.available}
    assert expected and expected <= recorded


@pytest.mark.parametrize("maturity,word", [("experimental", "EXPERIMENTAL"), ("shadow-validated", "CANDIDATE"),
                                           ("approved", "APPROVED_LIVE")])
def test_scenario_maturity_maps_to_a_registry_maturity(maturity, word):
    assert registry.SCENARIO_MATURITY[maturity] == word and word in registry.MATURITIES
