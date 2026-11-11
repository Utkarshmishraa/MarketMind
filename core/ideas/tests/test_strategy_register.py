"""Strategy register (owner 22 Oct 2026): changelog guard, stage derivation, trend rule, honest UNAVAILABLE, contract."""
from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from ideas import rule_version, strategy_register as sr

CONFIG = Path(sr.CONFIG_DIR)
ROW_KEYS = {"family", "label", "kind", "stage", "stage_reason", "rule_version", "evidence", "live", "backtest", "shadow", "trend",
            "changelog", "changelog_state"}
STAGES = set(sr.STAGE_ORDER)   # T-3075: PAPER for the forward paper trials


# ---- changelog guard ---------------------------------------------------------------------------------------------

def test_every_current_rule_version_has_a_changelog_entry():
    log = sr.load_changelog()
    have = {(e["family"], e["to_version"]) for e in log}
    current = rule_version.versions()
    assert current, "rule_sets.yaml declares families"
    missing = [(f, v) for f, v in current.items() if (f, v) not in have]
    research = yaml.safe_load((CONFIG / "research_strategies.yaml").read_text(encoding="utf-8"))["strategies"]
    missing += [(sid, s["version"]) for sid, s in research.items() if (sid, str(s["version"])) not in have]
    assert not missing, f"rule version changed without a config/rule_changelog.yaml entry: {missing}"


def test_held_position_readings_leave_the_rule_version_alone(tmp_path):
    """T-3194's exits.stop_read, position_alerts and at_the_line are read only by trades/ (a personal position's alerts):
    no idea's outcome changes, so no family starts a new sample. Any other value under exits still moves the version."""
    for name in ("rule_sets.yaml", "ideas.yaml", "signal_engine.yaml", "strategies.yaml"):
        shutil.copy(CONFIG / name, tmp_path / name)
    before = rule_version.versions(tmp_path)

    def changed(change):
        ideas = yaml.safe_load((CONFIG / "ideas.yaml").read_text(encoding="utf-8"))
        change(ideas["exits"])
        (tmp_path / "ideas.yaml").write_text(yaml.safe_dump(ideas), encoding="utf-8")
        return rule_version.versions(tmp_path)

    def readings(exits):
        exits["stop_read"]["confirm_prints"] += 1
        exits["position_alerts"]["deeper_r"] += 1
        exits["at_the_line"]["band_atr"] += 1
    assert changed(readings) == before
    moved = changed(lambda exits: exits["restart_after_stop"].update(after_minutes=99))
    for family in ("STAGED_BREAKOUT", "STAGED_BREAKDOWN", "INTRADAY_BREAKOUT", "INTRADAY_BREAKDOWN"):
        assert moved[family] != before[family]


def test_changelog_entries_are_complete_and_chained():
    raw = yaml.safe_load((CONFIG / sr.CHANGELOG).read_text(encoding="utf-8"))
    fields = ("family", "from_version", "to_version", "date", "what", "why", "evidence", "approval_ref")
    for e in raw["entries"]:
        assert set(fields) <= set(e), e
        assert all(str(e[k]).strip() for k in fields if k != "from_version"), e
    by: dict[str, list[dict]] = {}
    for e in sr.load_changelog():
        by.setdefault(e["family"], []).append(e)
    for fam, chain in by.items():
        assert chain[0]["from_version"] is None, f"{fam}: the first entry introduces the family"
        for a, b in zip(chain, chain[1:]):
            assert b["from_version"] == a["to_version"], f"{fam}: {b['from_version']} does not follow {a['to_version']}"


def test_missing_fields_say_not_recorded(tmp_path):
    (tmp_path / sr.CHANGELOG).write_text(yaml.safe_dump({"entries": [{"family": "X", "to_version": "x@1"}]}))
    (e,) = sr.load_changelog(tmp_path)
    assert e["from_version"] is None and e["why"] == "not recorded" and e["approval_ref"] == "not recorded"


# ---- stage ---------------------------------------------------------------------------------------------------------

def _cfg(**over):
    cfg = {"risk": {"idea_gate": {"mode": "enforce"}, "backtest_gate": {"mode": "shadow"}},
           "signal_engine": {"enabled": True, "gateway": {"mode": "observe"}},
           "ideas": {"equity": {"positional_followup_on_flash_stop": False}}}
    cfg.update(over)
    return cfg


def test_stage_derivation_from_config():
    assert sr.stage_of_idea_family("INTRADAY_44EMA_PULLBACK", _cfg(), False)[0] == sr.SHADOW
    assert sr.stage_of_idea_family("INTRADAY_44EMA_PULLBACK",
                                   _cfg(signal_engine={"enabled": True, "gateway": {"mode": "submit"}}), False)[0] == sr.UNCALIBRATED
    assert sr.stage_of_idea_family("POSITIONAL_FOLLOWUP", _cfg(), False)[0] == sr.OFF
    stage, why = sr.stage_of_idea_family("STAGED_BREAKOUT", _cfg(), False)
    assert stage == sr.UNCALIBRATED and "shadow" in why and "not held" in why
    assert sr.stage_of_idea_family("STAGED_BREAKOUT", _cfg(), True, True)[0] == sr.LIVE
    # T-1152: CERTIFIED without an owner approval reference is not LIVE
    stage, why = sr.stage_of_idea_family("STAGED_BREAKOUT", _cfg(), True)
    assert stage == sr.UNCALIBRATED and "CERTIFIED_NOT_APPROVED" in why
    assert sr.stage_of_research({"stage": "SHADOW", "enabled": True})[0] == sr.SHADOW
    assert sr.stage_of_research({"stage": "TESTED", "enabled": True})[0] == sr.RESEARCH
    assert sr.stage_of_research({"stage": "APPROVED", "enabled": True})[0] == sr.RESEARCH   # no approval reference
    assert sr.stage_of_research({"stage": "SHADOW", "enabled": False})[0] == sr.OFF


# ---- trend ---------------------------------------------------------------------------------------------------------

def _cell(version, ci, n=40, status="OK", family="F", verdict="ELIGIBLE", split="development"):
    return {"family": family, "rule_version": version, "gate_verdict": verdict, "split": split, "status": status, "n": n,
            "hit_rate": sum(ci) / 2 if ci else None, "hit_rate_ci": ci, "expectancy_r": {"n": n, "mean": 0.1, "ci": [0.0, 0.2]}}


def _scores(*cells):
    return {"status": "OK", "cells": list(cells), "min_n": 30, "label": "PAPER / SIMULATED"}


@pytest.mark.parametrize("cur,prev,state", [([0.6, 0.8], [0.3, 0.5], sr.IMPROVING), ([0.2, 0.4], [0.5, 0.7], sr.DEGRADING),
                                            ([0.4, 0.6], [0.5, 0.7], sr.FLAT)])
def test_trend_only_when_intervals_do_not_overlap(cur, prev, state):
    t = sr.trend("F", "v2", "v1", _scores(_cell("v2", cur), _cell("v1", prev)))
    assert t["state"] == state and t["basis"] == sr.TREND_BASIS


def test_trend_insufficient_without_a_scored_pair():
    assert sr.trend("F", "v2", None, _scores())["state"] == sr.INSUFFICIENT
    assert sr.trend("F", "v2", "v1", None)["state"] == sr.INSUFFICIENT
    below = _scores(_cell("v2", None, n=5, status="INSUFFICIENT_SAMPLE"), _cell("v1", [0.3, 0.5]))
    assert sr.trend("F", "v2", "v1", below)["state"] == sr.INSUFFICIENT
    other_split = _scores(_cell("v2", [0.6, 0.8], split="holdout"), _cell("v1", [0.3, 0.5]))
    assert sr.trend("F", "v2", "v1", other_split)["state"] == sr.INSUFFICIENT   # never compared across splits


def test_trend_mixed_cells_are_flat_with_a_reason():
    t = sr.trend("F", "v2", "v1", _scores(_cell("v2", [0.6, 0.8]), _cell("v1", [0.3, 0.5]),
                                          _cell("v2", [0.1, 0.2], verdict="HOLD"), _cell("v1", [0.4, 0.6], verdict="HOLD")))
    assert t["state"] == sr.FLAT and "disagree" in t["reason"]


def test_live_block_reuses_cells_of_the_current_version_only():
    b = sr.live_block("F", "v2", _scores(_cell("v2", [0.4, 0.6]), _cell("v1", [0.3, 0.5]),
                                         _cell("v2", None, n=4, status="INSUFFICIENT_SAMPLE", split="holdout")))
    assert b["state"] == "OK" and len(b["cells"]) == 2 and b["headline"]["n"] == 40
    assert b["headline"]["expectancy_r"] == 0.1 and b["headline"]["expectancy_r_ci"] == [0.0, 0.2]
    only_small = sr.live_block("F", "v2", _scores(_cell("v2", None, n=4, status="INSUFFICIENT_SAMPLE")))
    assert only_small["state"] == sr.INSUFFICIENT
    assert sr.live_block("F", "v2", _scores())["state"] == sr.INSUFFICIENT
    assert sr.live_block("F", "v2", {"status": "UNAVAILABLE", "reason": "not built"}) == {
        "state": sr.UNAVAILABLE, "reason": "not built", "cells": []}


# ---- shadow sources ------------------------------------------------------------------------------------------------

def test_observed_counts_per_family_with_outcomes(tmp_path):
    db = tmp_path / "live.sqlite3"
    conn = sqlite3.connect(db)
    conn.executescript("CREATE TABLE engine_signals (signal_id TEXT, status TEXT, payload_json TEXT);"
                       "CREATE TABLE observed_signal_outcomes (signal_id TEXT, status TEXT, hit_1r INTEGER, "
                       "first_event TEXT, r_at_1r REAL);")
    conn.executemany("INSERT INTO engine_signals VALUES (?,?,?)", [
        ("a", "observed", json.dumps({"family": "S01_ORB"})), ("b", "observed", json.dumps({"family": "S01_ORB"})),
        ("c", "observed", "{}"), ("d", "rejected", "{}")])
    conn.execute("INSERT INTO observed_signal_outcomes VALUES ('a','COMPLETE',1,'R1',1.0)")
    conn.commit(); conn.close()

    @contextmanager
    def connect():
        c = sqlite3.connect(db); c.row_factory = sqlite3.Row
        try:
            yield c
        finally:
            c.close()
    got = sr.observed_counts(connect)
    assert got["S01_ORB"]["observed"] == 2 and got["S01_ORB"]["outcomes"]["n"] == 1
    assert got["S01_ORB"]["outcomes"]["note"].startswith("too few to judge")
    assert got[sr.ENGINE_FAMILY]["observed"] == 1
    assert sr.observed_counts(None)["_state"] == sr.UNAVAILABLE


def test_research_ledger_counts_and_missing_file(tmp_path):
    assert sr.research_counts(tmp_path / "none.sqlite3")["_state"] == sr.UNAVAILABLE
    assert not (tmp_path / "none.sqlite3").exists(), "a read never creates the ledger"
    db = tmp_path / "engine.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE research_ledger (strategy_id TEXT, version TEXT, session TEXT, status TEXT, delivery TEXT)")
    conn.executemany("INSERT INTO research_ledger VALUES (?,?,?,?,?)", [
        ("S01_ORB", "s01-orb-1", "2026-10-20", "CANDIDATE", "OBSERVE"), ("S01_ORB", "s01-orb-1", "2026-10-21", "REJECTED", None)])
    conn.commit(); conn.close()
    got = sr.research_counts(db)["S01_ORB"]["s01-orb-1"]
    assert (got["decisions"], got["candidates"], got["rejected"], got["delivered"], got["sessions"]) == (2, 1, 1, 1, 2)


def test_research_ledger_path_follows_the_engine_env(monkeypatch, tmp_path):
    monkeypatch.setenv(sr.SIGNAL_DATA_ENV, str(tmp_path))
    assert sr.research_ledger_path() == tmp_path / "state" / "engine.sqlite3"


# ---- build -------------------------------------------------------------------------------------------------------

def test_build_joins_sources_and_states_every_missing_one():
    current = rule_version.versions()["STAGED_BREAKOUT"]
    backtest = {"state": "OK", "families": [{"family": "STAGED_BREAKOUT", "side": "CE", "trades": 250, "expectancy_rs": 12.5,
                                             "t1_rate": 0.41, "certification": "FAILED"}]}
    out = sr.build(scores=lambda: _scores(_cell(current, [0.4, 0.6], family="STAGED_BREAKOUT")),
                   backtest=lambda: backtest, registry=lambda: {"settings": [
                       {"id": "rules.option_idea_levels", "status": "UNCALIBRATED", "source": {"kind": "yaml", "file": "core/config/ideas.yaml", "path": "options"}}]},
                   evidence=lambda: (_ for _ in ()).throw(OSError("gone")),
                   observed=lambda: {"S01_ORB": {"observed": 3, "outcomes": {"n": 0}}},
                   research=lambda: {"_state": sr.UNAVAILABLE, "_reason": "not mounted"})
    rows = {r["family"]: r for r in out["families"]}
    assert set(rows) >= set(rule_version.versions()) | {"S01_ORB", "S02_TREND_PULLBACK", "S03_VOL_COMPRESSION"}
    for r in rows.values():
        assert ROW_KEYS <= set(r) and r["stage"] in STAGES and r["changelog_state"] == "OK"
    st = rows["STAGED_BREAKOUT"]
    assert st["stage"] == sr.UNCALIBRATED   # FAILED certification, backtest gate in shadow
    assert st["live"]["state"] == "OK" and st["backtest"]["sides"][0]["certification"] == "FAILED"
    assert st["evidence"]["registry"]["counts"] == {"UNCALIBRATED": 1}
    assert st["evidence"]["measured_edge"]["verdict"] == sr.UNAVAILABLE and out["sources"]["family_evidence"] == sr.UNAVAILABLE
    assert st["rule_version"]["label"] == "staged-v1" and st["rule_version"]["previous"]
    assert st["changelog"][0]["to_version"] == current   # newest first
    assert rows["S01_ORB"]["shadow"]["observed"] == 3 and rows["S01_ORB"]["shadow"]["ledger"]["state"] == sr.UNAVAILABLE
    assert rows["S01_ORB"]["live"]["state"] == "NOT_APPLICABLE"
    assert rows[sr.ENGINE_FAMILY]["stage"] == sr.SHADOW
    stages = [r["stage"] for r in out["families"]]
    assert stages == sorted(stages, key=list(sr.STAGE_ORDER).index)   # T-3075: PAPER after SHADOW


def test_t2874_every_family_says_how_long_its_backtest_trades_are_held():
    """T-2874 (live check 6 Nov: 'Stock breakout (cash)' showed no horizon): a side's own horizon from the summary row,
    a stock family's holding period before any backtest row, and no guessed option horizon for an unrun family."""
    side_h = {"state": "OK", "label": "SAME_DAY_PLAN_EXIT", "sessions": 1, "idea_horizon": "OPTION"}
    backtest = {"state": "OK", "families": [{"family": "STAGED_BREAKOUT", "side": "CE", "trades": 250, "horizon": side_h}]}
    flash = {"state": "OK", "label": "3_SESSIONS", "sessions": 3, "idea_horizon": "FLASH"}

    def horizon(family, side):
        return flash if family in ("BREAKOUT", "PULLBACK") else {"state": "OK", "label": "2_SESSIONS", "sessions": 2,
                                                                 "idea_horizon": "OPTION"}
    rows = {r["family"]: r for r in sr.build(backtest=lambda: backtest, horizon=horizon)["families"]}
    assert rows["STAGED_BREAKOUT"]["backtest"]["horizon"] == side_h
    assert rows["STAGED_BREAKOUT"]["backtest"]["sides"][0]["horizon"] == side_h
    assert rows["BREAKOUT"]["backtest"]["state"] == "NONE" and rows["BREAKOUT"]["backtest"]["horizon"] == flash
    assert rows["INTRADAY_BREAKOUT"]["backtest"]["horizon"] is None   # an option family with no row: never guessed


def test_t2874_compute_reads_the_real_horizon_config(tmp_path):
    summary = {"state": "OK", "families": []}
    rows = {r["family"]: r for r in sr.compute(tmp_path / "trading.sqlite3", None, summary)["families"]}
    hold = rows["BREAKOUT"]["backtest"]["horizon"]
    assert hold["state"] == "OK" and hold["idea_horizon"] == "FLASH" and hold["sessions"] >= 1


def test_build_without_any_source_is_unavailable_not_zero():
    out = sr.build()
    assert set(out["sources"].values()) == {sr.UNAVAILABLE}
    for r in out["families"]:
        if r["kind"] != "RESEARCH_STRATEGY":
            assert r["live"]["state"] == sr.UNAVAILABLE and r["backtest"]["state"] == sr.UNAVAILABLE


def test_a_rule_change_without_changelog_shows_missing(tmp_path):
    for name in ("rule_sets.yaml", "ideas.yaml", "signal_engine.yaml", "strategies.yaml", "risk.yaml",
                 "research_strategies.yaml", sr.CHANGELOG):
        shutil.copy(CONFIG / name, tmp_path / name)
    ideas = yaml.safe_load((tmp_path / "ideas.yaml").read_text(encoding="utf-8"))
    ideas["exits"]["restart_after_stop"]["after_minutes"] = 99   # an option exit rule: no equity family reads it
    (tmp_path / "ideas.yaml").write_text(yaml.safe_dump(ideas), encoding="utf-8")
    rows = {r["family"]: r for r in sr.build(tmp_path)["families"]}
    assert rows["STAGED_BREAKOUT"]["changelog_state"] == "MISSING"
    assert rows["STAGED_BREAKOUT"]["rule_version"]["previous"] is None
    assert rows["BREAKOUT"]["changelog_state"] == "OK"


# ---- contract ----------------------------------------------------------------------------------------------------

def test_compute_contract_read_only(tmp_path):
    """T-3273: the register is a part of the prepared Backtest view (its route is gone); built from the kept answer."""
    body = sr.compute(tmp_path / "trading.sqlite3", None, {"state": "UNAVAILABLE", "reason": "no cache"})
    assert body["schema"] == sr.SCHEMA and body["decision_support_only"] is True
    assert {"families", "stage_rule", "trend_basis", "sources", "min_n_source", "changelog_file"} <= set(body)
    assert body["sources"]["paper_ledger"] == sr.UNAVAILABLE   # no ledger file: stated, never zero
    assert all(ROW_KEYS <= set(r) for r in body["families"])
    assert not list(tmp_path.iterdir()), "a GET creates no file"
