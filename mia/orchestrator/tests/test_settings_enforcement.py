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


def _gate_and_checks():
    import yaml
    from orchestrator.ideas import risk_gate
    gate = yaml.safe_load((so.MIA_DIR / "config" / "risk.yaml").read_text(encoding="utf-8"))["idea_gate"]
    return gate, risk_gate


def test_the_no_trade_opening_row_says_what_the_code_does_now():
    # T-920: the row cited "idea_gate.non_blocking_checks includes opening_window", a check T-874 retired. Now: the value
    # is null, the check is in REMOVED_CHECKS and in no checks list, and the alert quiet window has its own 0.
    import yaml
    gate, risk_gate = _gate_and_checks()
    risk_yaml = yaml.safe_load((so.MIA_DIR / "config" / "risk.yaml").read_text(encoding="utf-8"))
    alerts = yaml.safe_load((so.MIA_DIR / "config" / "alerts.yaml").read_text(encoding="utf-8"))
    assert risk_yaml["session_rules"]["opening_session_no_trade_minutes"] is None
    assert "opening_window" in risk_gate.REMOVED_CHECKS
    assert all("opening_window" not in names for names in gate["checks"].values())
    assert alerts["opening_quiet"]["minutes"] == 0
    row = {e["id"]: e for e in so.load_registry()["settings"]}["limits.no_trade_opening"]
    assert row["enforcement"] == "NOT_ENFORCED"
    assert "REMOVED_CHECKS" in row["enforcement_evidence"]
    assert "non_blocking_checks includes opening_window" not in row["enforcement_evidence"]


def test_enforcement_evidence_names_only_checks_the_code_has():
    # T-920 (general): a registry row may not cite an idea-gate check, a risk.yaml idea_gate list membership or a
    # RiskEngine code that the code does not have. A retired check may be named only together with REMOVED_CHECKS.
    import re
    gate, risk_gate = _gate_and_checks()
    known = set(risk_gate.CHECKS) | set(risk_gate.REMOVED_CHECKS)
    risk_source = (so.MIA_DIR / "orchestrator" / "risk.py").read_text(encoding="utf-8")
    wrong = []
    for row in so.load_registry()["settings"]:
        ev = str(row.get("enforcement_evidence") or "")
        rid = row["id"]
        for name in known:
            if re.search(rf"\b{name}\b", ev) and name in risk_gate.REMOVED_CHECKS and "REMOVED_CHECKS" not in ev:
                wrong.append(f"{rid}: cites retired check {name}")
        claims = re.findall(r"idea_gate\.(\w+) includes (\w+)", ev)
        claims += [(lst, name) for name, lst in re.findall(r"\b(\w+) is in (?:risk\.yaml )?idea_gate\.(\w+)", ev)]
        for lst, name in claims:
            if name not in (gate.get(lst) or []):
                wrong.append(f"{rid}: {name} is not in idea_gate.{lst}")
        for name in re.findall(r"\b(\w+) check in orchestrator/ideas/risk_gate\.py", ev):
            if name not in risk_gate.CHECKS or name in risk_gate.REMOVED_CHECKS:
                wrong.append(f"{rid}: no active {name} check in risk_gate.py")
        if "risk.py" in ev:   # an UPPER_CASE code or name must exist in risk.py or in another file the row names
            named = {so.MIA_DIR / f for f in re.findall(r"\b(orchestrator/[\w/]+\.py)\b", ev)}
            sources = risk_source + "".join(f.read_text(encoding="utf-8") for f in named if f.is_file())
            for code in re.findall(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b", ev):
                if code not in sources:
                    wrong.append(f"{rid}: {code} is not in orchestrator/risk.py or a file the row names")
    assert wrong == []
