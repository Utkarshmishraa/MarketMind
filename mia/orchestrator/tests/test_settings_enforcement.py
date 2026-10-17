"""T-363 (S-030..032): every settings-registry row declares what the code does with it."""
from __future__ import annotations

from orchestrator import settings_overview as so


def test_every_row_has_a_valid_enforcement_field():
    registry = so.load_registry()
    missing = [e["id"] for e in registry["settings"] if e.get("enforcement") not in so.ENFORCEMENT_VALUES]
    assert missing == []
    assert so.registry_problems(registry) == []


def test_missing_enforcement_is_a_registry_problem():
    registry = {"groups": {"limits": {}}, "settings": [{
        "id": "limits.x", "group": "limits", "source": {"kind": "manual"}, "label": "x", "meaning": "m", "unit": "u",
        "range": "r", "risk_class": "DISPLAY", "status": "UNCALIBRATED", "decided_by": "USER", "how_to_change": "h"}]}
    problems = so.registry_problems(registry)
    assert any("missing enforcement" in p for p in problems)


def test_rows_in_the_overview_carry_the_registry_field_not_a_derived_map():
    registry = so.load_registry()
    rows = so.build_rows(registry, so.Files(), {}, "any")
    by_id = {e["id"]: e["enforcement"] for e in registry["settings"]}
    assert {r["id"]: r["enforcement"] for r in rows} == by_id


def test_settings_nothing_reads_are_not_enforced():
    # independent expectation from the audit (S-032 / L-004 / C-007): these have no reader in the code
    registry = {e["id"]: e for e in so.load_registry()["settings"]}
    for rid in ("rules.max_entry_distance_pct", "rules.max_trigger_latency_s", "rules.indicator_min_candles"):
        if rid in registry:
            assert registry[rid]["enforcement"] == "NOT_ENFORCED", rid


def test_the_last_entry_time_label_follows_the_code_that_blocks_it():
    # Owner 17 Oct: Settings said ADVISORY while T-905 made risk.py block PAST_ENTRY_CUTOFF (fails closed). The label must
    # follow the code: blocking in the RiskEngine (not a soft code) and a blocking idea-gate check -> ENFORCED.
    import yaml
    from orchestrator import risk
    registry = {e["id"]: e for e in so.load_registry()["settings"]}
    gate = yaml.safe_load((so.MIA_DIR / "config" / "risk.yaml").read_text(encoding="utf-8"))["idea_gate"]
    source = (so.MIA_DIR / "orchestrator" / "risk.py").read_text(encoding="utf-8")
    assert '"PAST_ENTRY_CUTOFF"' in source and '"ENTRY_CUTOFF_UNAVAILABLE"' in source
    assert not {"PAST_ENTRY_CUTOFF", "ENTRY_CUTOFF_UNAVAILABLE"} & set(risk._SOFT_CODES)
    assert "last_entry_time" not in gate["non_blocking_checks"]
    row = registry["limits.last_entry_time"]
    assert row["enforcement"] == "ENFORCED"
    assert "ADVISORY" not in row["meaning"] and "never blocked" not in row["meaning"]
