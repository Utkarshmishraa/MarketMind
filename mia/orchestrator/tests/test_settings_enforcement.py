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
    for rid in ("rules.max_entry_distance_pct", "rules.max_trigger_latency_s"):
        if rid in registry:
            assert registry[rid]["enforcement"] == "NOT_ENFORCED", rid


def test_indicator_min_candles_is_enforced_because_the_snapshot_reads_it():
    # C-007 was fixed by T-369: compute_snapshot gates every indicator on indicators.yaml minimum_candles, so the row
    # must say ENFORCED (it said NOT_ENFORCED until 22 Oct). The label follows the code.
    import inspect
    from orchestrator import indicators
    assert "minimum_candles()" in inspect.getsource(indicators.compute_snapshot)
    assert set(indicators.minimum_candles()) >= {"EMA_20", "EMA_50", "EMA_200", "SUPERTREND", "RSI", "BOLLINGER_BANDS"}
    row = {e["id"]: e for e in so.load_registry()["settings"]}["rules.indicator_min_candles"]
    assert row["enforcement"] == "ENFORCED"
    assert "minimum_candles()" in row["enforcement_evidence"]


