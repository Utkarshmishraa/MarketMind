"""T-4336 (owner 21 Nov 2026: "everything must be studied; nothing left untested"): the calibration record of a setting.

A row that is UNCALIBRATED or UNVALIDATED carries a ``calibration`` block (class, state, why, next). It leaves the
calibration-due report only through a recorded study, a citation, a documented effect or a justified reclassification;
a row that was never classified stays in the report and is counted as not classified. SIMULATED rows plus the real
registry. Fails on the old code (no calibration block, no class tally)."""
from __future__ import annotations

import pytest

from ideas import settings_overview as so


def row(i, status="UNCALIBRATED", cal=None, risk="TRADING_RULE", enforcement="ENFORCED", where="core/config/risk.yaml : a"):
    return {"id": i, "label": f"Label {i}", "status": status, "risk_class": risk, "enforcement": enforcement, "where": where,
            "enforcement_evidence": "x", "decided_by": "ARCHITECT", "calibration": cal}


OPEN = {"class": "MARKET", "state": "DUE_STUDY", "data": "exists", "why": "Because.", "next": "Run the study."}


def test_a_closed_row_leaves_the_report_and_an_open_row_stays_with_its_reason():
    rows = [row("a", cal=OPEN), row("b", status="OWNER_CHOICE", cal={"class": "OPERATIONAL", "state": "OPERATIONAL"}),
            row("c", status="UNVALIDATED", cal={"class": "SAFETY", "state": "EFFECT_DOCUMENTED", "why": "A switch."}), row("d")]
    report = so.calibration_due(rows)
    ids = {v["id"]: v for g in report["rules"] for v in g["values"]}
    assert set(ids) == {"a", "d"}                                    # b and c are closed, d was never classified
    assert ids["a"]["state"] == "DUE_STUDY" and ids["a"]["why"] == "Because." and ids["a"]["next"] == "Run the study."
    assert ids["d"]["state"] == "NOT_CLASSIFIED" and ids["d"]["class"] is None
    assert report["closed"] == {"count": 2, "by_state": {"EFFECT_DOCUMENTED": 1, "OPERATIONAL": 1},
                                "by_class": {"OPERATIONAL": 1, "SAFETY": 1}, "by_verdict": {}}   # stage 3: by_verdict (no study here)


def test_the_report_counts_by_class_and_by_state():
    rows = [row("a", cal=OPEN), row("b", cal={**OPEN, "state": "NEEDS_DATA"}),
            row("c", cal={**OPEN, "class": "SOURCE", "state": "SOURCE_DUE"}), row("d")]
    report = so.calibration_due(rows)
    assert report["by_class"] == {"MARKET": 2, "NOT_CLASSIFIED": 1, "SOURCE": 1}
    assert report["by_state"] == {"DUE_STUDY": 1, "NEEDS_DATA": 1, "NOT_CLASSIFIED": 1, "SOURCE_DUE": 1}
    assert report["count"] == sum(report["by_class"].values()) == sum(report["by_state"].values())


def test_a_recorded_study_closes_a_row_only_with_every_field_and_a_real_record(tmp_path):
    study = {"id": "c1", "verdict": "KEPT", "record": "core/backtest/studies/results/none.json", "span": "2018-2021 / 2022-2025",
             "n": 100, "metric": "net R", "range": "1.0-2.0", "date": "2026-11-22"}
    entry = {"id": "s", "status": "UNCALIBRATED", "calibration": {"class": "MARKET", "state": "STUDIED", "study": study}}
    assert so.calibration_problems(entry, tmp_path) == ["s: study.record core/backtest/studies/results/none.json is not a file in the repository"]
    (tmp_path / "core/backtest/studies/results").mkdir(parents=True)
    (tmp_path / study["record"]).write_text("{}", encoding="utf-8")
    assert so.calibration_problems(entry, tmp_path) == []
    entry["calibration"]["study"] = {**study, "n": None, "verdict": "INSUFFICIENT"}
    problems = so.calibration_problems(entry, tmp_path)
    assert "s: study.n missing" in problems and "s: an INSUFFICIENT study is NEEDS_DATA, not STUDIED" in problems
    assert "s: STUDIED needs a study block" in so.calibration_problems({**entry, "calibration": {"class": "MARKET", "state": "STUDIED"}})[0]


def test_the_rules_of_a_calibration_block():
    bad = lambda cal, status="UNCALIBRATED": so.calibration_problems({"id": "x", "status": status, "calibration": cal})
    assert bad(None) == ["x: UNCALIBRATED needs a calibration block (class, state, why, next)"]
    assert so.calibration_problems({"id": "x", "status": "VALIDATED"}) == []
    assert any("bad calibration class" in p for p in bad({"class": "MISC", "state": "DUE_STUDY"}))
    assert any("needs next" in p for p in bad({"class": "MARKET", "state": "DUE_STUDY", "why": "w", "data": "exists"}))
    assert any("needs data" in p for p in bad({"class": "MARKET", "state": "NEEDS_DATA", "why": "w", "next": "n"}))
    assert any("SOURCE_DUE belongs to class SOURCE" in p for p in bad({**OPEN, "state": "SOURCE_DUE"}))
    assert any("OPERATIONAL is class OPERATIONAL and status OWNER_CHOICE" in p for p in bad({"class": "OPERATIONAL", "state": "OPERATIONAL"}))
    assert bad({"class": "OPERATIONAL", "state": "OPERATIONAL"}, "OWNER_CHOICE") == []
    assert any("EFFECT_DOCUMENTED is class SAFETY" in p for p in bad({"class": "MARKET", "state": "EFFECT_DOCUMENTED", "why": "w"}))
    assert any("open calibration state" in p for p in bad(OPEN, "VALIDATED"))


@pytest.fixture(scope="module")
def registry() -> dict:
    return so.load_registry()


def test_every_due_row_of_the_real_registry_is_classified_with_a_reason_and_a_next_step(registry):
    assert so.registry_problems(registry) == []
    for e in registry["settings"]:
        if e["status"] in so.CALIBRATION_STATUSES:
            cal = e["calibration"]
            if cal["state"] in so.CALIBRATION_OPEN:
                assert cal["why"].strip() and cal["next"].strip() and cal["data"] in so.CALIBRATION_DATA, e["id"]


def test_a_row_reclassified_as_operational_says_why_in_its_own_words(registry):
    ops = [e for e in registry["settings"] if (e.get("calibration") or {}).get("class") == "OPERATIONAL"]
    assert ops, "expected the justified reclassifications"
    for e in ops:
        assert e["status"] == so.OWNER_CHOICE and len(e["choice"]) > 60 and e["risk_class"] != "SAFETY_LIMIT", e["id"]
    assert len({e["choice"] for e in ops}) >= len(ops) - 6      # per setting, never one blanket sentence (shared by at most a group)


def test_the_real_report_ties_out_and_hides_nothing(registry):
    rows = so.build_rows(registry, so.Files(), {})
    report = so.calibration_due(rows)
    assert report["count"] == sum(g["count"] for g in report["rules"]) == sum(report["by_class"].values())
    listed = {v["id"] for g in report["rules"] for v in g["values"]}
    still = {e["id"] for e in registry["settings"] if e["status"] in so.CALIBRATION_STATUSES
             and e["calibration"]["state"] not in so.CALIBRATION_CLOSED}
    assert listed == still
    assert "NOT_CLASSIFIED" not in report["by_class"]


STUDY = {"id": "S", "verdict": "KEPT", "record": "core/config/settings_registry.yaml", "span": "s", "n": 5, "metric": "m", "range": "r", "date": "2026-11-21"}


def test_stage_3_a_waiting_study_names_when_it_can_run_and_the_report_says_what_the_studies_found():
    bad = lambda cal, status="UNCALIBRATED": so.calibration_problems({"id": "x", "status": status, "calibration": cal})
    waiting = {"class": "MARKET", "state": "NEEDS_DATA", "why": "w", "next": "n", "data": "partial"}
    assert any("NEEDS_DATA needs earliest" in p for p in bad(waiting))
    assert bad({**waiting, "earliest": "2026-12-11 (40 recorded sessions)"}) == []
    assert bad({"class": "MARKET", "state": "STUDIED", "study": {**STUDY, "verdict": "NO_EDGE"}}) == []     # context only, no measured edge
    assert any("bad study verdict" in p for p in bad({"class": "MARKET", "state": "STUDIED", "study": {**STUDY, "verdict": "BEST"}}))
    rows = [row("a", cal={"class": "MARKET", "state": "STUDIED", "study": {**STUDY, "verdict": "NO_EDGE"}}),
            row("b", cal={"class": "MARKET", "state": "STUDIED", "study": {**STUDY, "verdict": "KEPT"}}),
            row("c", cal={**waiting, "earliest": "2026-12-11"})]
    report = so.calibration_due(rows)
    assert report["closed"]["by_verdict"] == {"KEPT": 1, "NO_EDGE": 1}
    assert report["rules"][0]["values"][0]["earliest"] == "2026-12-11"

