"""T-3751 (1): the calibration-due report. Every registry value that is UNCALIBRATED or UNVALIDATED, by the rule it feeds,
the ones the code acts on as a trading rule or safety limit first. A report only: it changes and switches off nothing.
SIMULATED registry rows; no file reads. Fails on the old code (no such report)."""
from __future__ import annotations

from ideas import settings_overview as so

NOW = None


def row(i, status, risk="TRADING_RULE", enforcement="ENFORCED", where="core/config/risk.yaml : a", feeds="ideas/x.py gate"):
    return {"id": i, "label": f"Label {i}", "status": status, "risk_class": risk, "enforcement": enforcement, "where": where,
            "enforcement_evidence": feeds, "decided_by": "ARCHITECT"}


ROWS = [row("a", "UNCALIBRATED"), row("b", "UNVALIDATED", risk="DISPLAY", enforcement="ADVISORY"),
        row("c", "VALIDATED"), row("d", "NOT_APPLICABLE"),
        row("e", "UNCALIBRATED", risk="SAFETY_LIMIT", where="core/config/strategies.yaml : s"),
        row("f", "UNCALIBRATED", risk="DISPLAY", enforcement="ADVISORY", where="core/config/strategies.yaml : t"),
        row("g", "UNVALIDATED", where="environment variable ORCHESTRATOR_X")]


def test_only_values_not_yet_calibrated_or_validated_are_due_grouped_by_the_rule_they_feed():
    report = so.calibration_due(ROWS)
    assert report["count"] == 5 and report["of"] == 7 and report["decides"] == 3
    assert [(g["rule"], g["count"], g["decides"]) for g in report["rules"]] == [
        ("risk", 2, 1), ("strategies", 2, 1), ("environment", 1, 1)]
    ids = {v["id"] for g in report["rules"] for v in g["values"]}
    assert ids == {"a", "b", "e", "f", "g"}          # validated and not-applicable values are not due


def test_the_values_that_decide_come_first_and_each_is_named_by_its_registry_id():
    report = so.calibration_due(ROWS)
    risk = next(g for g in report["rules"] if g["rule"] == "risk")
    assert [v["id"] for v in risk["values"]] == ["a", "b"] and risk["values"][0]["decides"] is True
    assert set(risk["values"][0]) == {"id", "label", "status", "decides", "class", "state", "why", "next"}   # slim: the rest is the row's own field under its id
    assert risk["values"][0]["state"] == "NOT_CLASSIFIED"   # T-4336: a row with no calibration block is still due, never dropped
    assert risk["values"][1]["decides"] is False
    assert report["rules"][0]["decides"] >= report["rules"][-1]["decides"]


def test_it_is_a_report_not_a_gate_and_nothing_is_changed():
    before = [dict(r) for r in ROWS]
    report = so.calibration_due(ROWS)
    assert ROWS == before and "never a gate" in report["not_this"]
    assert so.calibration_due([])["count"] == 0 and so.calibration_due([])["rules"] == []


def test_the_overview_carries_the_report_from_the_real_registry():
    registry = so.load_registry()
    rows = so.build_rows(registry, so.Files(), {})
    report = so.calibration_due(rows)
    due = [r for r in registry["settings"] if r.get("status") in so.CALIBRATION_STATUSES
           and (r.get("calibration") or {}).get("state") not in so.CALIBRATION_CLOSED]
    assert report["count"] == len(due) > 0
