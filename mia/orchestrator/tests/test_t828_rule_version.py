"""T-828 (paper ledger, owner go-ahead 16 Oct 2026): a per-family rule version on every idea event, so a change to one
family's rules starts a new sample for that family only. config_id hashes all config, so before this any edit split
every family's sample. SIMULATED ideas; temporary config copies; no Kite, no orders."""
from __future__ import annotations

import shutil
import sqlite3

import pytest
import yaml

from orchestrator import rule_version as rv
from orchestrator import session_outcomes as so
from orchestrator.tests.test_t236_session_outcomes import ACT, DAY, T1, by_id, make, store
from replay_lab.outcomes import load_costs

FAMILIES = ("STAGED_BREAKOUT", "STAGED_BREAKDOWN", "INTRADAY_BREAKOUT", "BREAKOUT", "PULLBACK", "INTRADAY_44EMA_PULLBACK")


@pytest.fixture
def cfg(tmp_path):
    out = tmp_path / "config"
    shutil.copytree(rv.CONFIG_DIR, out)
    return out


def edit(path, fn):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def test_t828_every_declared_family_is_versioned():
    v = rv.versions()
    for family in FAMILIES:
        assert "@" in v[family] and not v[family].startswith("UNVERSIONED"), (family, v.get(family))
    assert v["STAGED_BREAKOUT"] == v["STAGED_BREAKDOWN"]          # one rule set, two directions
    assert rv.rule_version("NO_SUCH_FAMILY") == "UNVERSIONED:NO_SUCH_FAMILY"


def test_t828_bump_one_family_key_changes_only_that_family(cfg):
    before = rv.versions(cfg)
    edit(cfg / "ideas.yaml", lambda d: d["staged"].update(stop_atr=d["staged"]["stop_atr"] + 0.01))
    after = rv.versions(cfg)
    assert after["STAGED_BREAKOUT"] != before["STAGED_BREAKOUT"]   # old code: no per-family version at all
    for family in ("INTRADAY_BREAKOUT", "BREAKOUT", "PULLBACK", "INTRADAY_44EMA_PULLBACK", "INDEX_LEVELS"):
        assert after[family] == before[family], family


def test_t828_excluded_subpath_and_other_equity_family(cfg):
    before = rv.versions(cfg)
    edit(cfg / "ideas.yaml", lambda d: d["staged"].update(index_target_atr=[0.3, 0.5, 1.0]))   # index plan only
    mid = rv.versions(cfg)
    assert mid["STAGED_BREAKOUT"] == before["STAGED_BREAKOUT"] and mid["INDEX_LEVELS"] != before["INDEX_LEVELS"]
    edit(cfg / "ideas.yaml", lambda d: d["equity"]["pullback"].update(_t828_probe=1))
    after = rv.versions(cfg)
    assert after["PULLBACK"] != mid["PULLBACK"] and after["BREAKOUT"] == mid["BREAKOUT"]


def test_t828_unrelated_edits_change_no_family(cfg):
    before = rv.versions(cfg)
    edit(cfg / "ideas.yaml", lambda d: (d["monitoring"].update(_t828_probe=1), d["notifications"].update(min_equity_score=61)))
    (cfg / "risk.yaml").write_text((cfg / "risk.yaml").read_text(encoding="utf-8") + "\n# T-828 comment-only edit\n", encoding="utf-8")
    edit(cfg / "strategies.yaml", lambda d: d["families"]["INTRADAY_BREAKOUT"].update(status="VALIDATED"))   # a verdict
    assert rv.versions(cfg) == before


def test_t828_stamped_on_every_event_and_reported_per_version(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("A", [ACT, T1], "ACTIVE")])
    idea = s.ideas(events="full")[0]
    want = rv.rule_version("STAGED_BREAKOUT")
    assert idea["events"] and all(e["rule_version"] == want for e in idea["events"])
    report = so.build(s, DAY, load_costs())
    assert by_id(report)["A"]["rule_version"] == want
    assert list(report["summary"]["by_family_version"]["STAGED_BREAKOUT"]) == [want]


def test_t828_legacy_rows_are_their_own_bucket_and_the_version_is_immutable(tmp_path):
    s = store(tmp_path)
    s.save_ideas([make("A", [ACT, T1], "ACTIVE")])
    with sqlite3.connect(s.database_path) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE idea_events SET rule_version='other@0' WHERE idea_id='A'")
        conn.execute("DROP TRIGGER idea_events_rule_version_fixed")      # as a database stored before T-828
        conn.execute("UPDATE idea_events SET rule_version=NULL WHERE idea_id='A'")
    s.initialize()                                                      # migration is idempotent; trigger back
    assert all(e["rule_version"] == rv.LEGACY for e in s.ideas(events="full")[0]["events"])
    assert by_id(so.build(s, DAY, load_costs()))["A"]["rule_version"] == rv.LEGACY
    with sqlite3.connect(s.database_path) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE idea_events SET rule_version='x@1' WHERE idea_id='A'")
