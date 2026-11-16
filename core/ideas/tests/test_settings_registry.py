"""R-091 completeness guard: nobody has to remember the settings, because a setting cannot exist unexplained.

Every leaf key of core/config/*.yaml, core/backtest/settings.yaml and deploy/ops.conf must be covered by an entry of
core/config/settings_registry.yaml or by an `ignored` pattern WITH a reason, and every registry path must exist.
If this test fails after you added a setting: add an entry to the registry (label, meaning, unit, range, risk_class,
status, decided_by, how_to_change) or, for plumbing nobody needs to remember, an `ignored` rule with a reason.
"""
from __future__ import annotations

import copy

import pytest

from ideas import settings_overview as so


@pytest.fixture(scope="module")
def registry() -> dict:
    return so.load_registry()


def test_every_setting_is_registered_or_ignored_with_a_reason(registry):
    missing = so.uncovered(registry)
    assert not missing, ("settings nobody explained (add to core/config/settings_registry.yaml): "
                         + "; ".join(f"{rel} {leaf}" for rel, leaf in missing))


def test_registry_is_valid_and_every_path_exists(registry):
    assert so.registry_problems(registry) == []


def test_registry_has_all_groups_and_a_sensible_size(registry):
    groups = {e["group"] for e in registry["settings"]}
    assert groups == {"limits", "rules", "engine", "alerts", "data", "ops", "safety"}
    assert len(registry["settings"]) >= 60


def test_the_limits_at_a_glance_tags_exist_exactly_once(registry):
    tags = [e["glance"] for e in registry["settings"] if e.get("glance")]
    assert sorted(tags) == sorted(set(tags))
    # T-882 / T-874 (owner 16 Oct: no personal rules): 1R, the daily budget, max trades and the opening window are gone
    assert {"capital_base", "last_entry", "engine_mode", "risk_gate", "backtest_gate"} <= set(tags)
    assert not {"one_r", "daily_budget", "max_trades", "no_trade_window", "forwarding"} & set(tags)   # T-1183
    assert "trading_mode" not in tags and not {"rules.trading_mode", "rules.risk_yaml_mode"} & {
        e["id"] for e in registry["settings"]}   # T-2122: the trading mode is deleted


def test_secret_entries_carry_no_value_or_default(registry):
    secrets = [e for e in registry["settings"] if (e.get("source") or {}).get("secret")]
    assert secrets, "expected at least one secret entry (Kite)"
    for entry in secrets:
        assert entry.get("default") in (None, "")
        assert entry["source"]["kind"] == "env"


def test_the_guard_catches_an_unregistered_new_key(registry, tmp_path):
    root = tmp_path / "repo"
    (root / "core" / "config").mkdir(parents=True)
    (root / "core" / "config" / "risk.yaml").write_text("trading:\n  max_trades_per_day: 2\n  brand_new_limit: 9\n", encoding="utf-8")
    small = {"settings": [{"source": {"kind": "yaml", "file": "core/config/risk.yaml", "path": "trading.max_trades_per_day"}}],
             "ignored": []}
    assert so.uncovered(small, root) == [("core/config/risk.yaml", "trading.brand_new_limit")]
    small["ignored"] = [{"file": "core/config/risk.yaml", "pattern": "trading.brand_*", "reason": "test"}]
    assert so.uncovered(small, root) == []


def test_the_guard_catches_a_registry_path_that_does_not_exist(registry):
    broken = copy.deepcopy(registry)
    broken["settings"][0]["source"]["path"] = "trading.no_such_key"
    problems = so.registry_problems(broken)
    assert any("no_such_key" in p for p in problems)


def test_a_stale_ignore_rule_is_reported(registry):
    stale = copy.deepcopy(registry)
    stale["ignored"].append({"file": "core/config/risk.yaml", "pattern": "nothing.*", "reason": "stale"})
    assert any("matches no key" in p for p in so.registry_problems(stale))


def test_an_owner_choice_says_why_and_is_never_a_safety_limit(registry):
    """T-1023 (16 Nov 2026): OWNER_CHOICE is a status (old code: 'bad status'); it needs its choice sentence."""
    rows = copy.deepcopy(registry)
    row = next(r for r in rows["settings"] if r["id"] == "ops.startup_warm_retry_limit")
    assert row["status"] == "OWNER_CHOICE" and row["choice"].strip()
    assert not [p for p in so.registry_problems(rows) if p.startswith("ops.startup_warm_retry_limit")]
    row.pop("choice")
    assert "ops.startup_warm_retry_limit: OWNER_CHOICE needs choice (why it is a choice, not a market value to fit)" in         so.registry_problems(rows)
    row.update(choice="a choice", risk_class="SAFETY_LIMIT")
    assert any(p.startswith("ops.startup_warm_retry_limit: a SAFETY_LIMIT is never only a choice")
               for p in so.registry_problems(rows))


def test_no_operations_or_presentation_switch_is_left_uncalibrated(registry):
    """T-1023: UNCALIBRATED is left for market thresholds; these are switches, words or plumbing (old registry: UNCALIBRATED)."""
    by_id = {r["id"]: r for r in registry["settings"]}
    for rid in ("rules.pullback_read_run", "rules.my_strategies_words_and_times", "ops.vm_free_hold_mb",
                "data.kite_limiter_queue", "alerts.budget"):
        assert by_id[rid]["status"] == "OWNER_CHOICE", rid
    for rid in ("rules.max_premium_chase_pct", "alerts.max_entry_age", "rules.costs_slippage"):   # fits pending
        assert by_id[rid]["status"] == "UNCALIBRATED", rid


def _yaml_default_mismatches(registry: dict) -> list[str]:
    """O-03/O-04: every yaml-sourced entry that has a path and a `default` must equal the value in the file."""
    files = so.Files()
    bad = []
    for entry in registry["settings"]:
        src = entry.get("source") or {}
        if src.get("kind") != "yaml" or not src.get("path") or "default" not in entry:
            continue
        actual = so.get_path(files.load(src["file"]), src["path"])
        if so._norm(actual) != so._norm(entry["default"]):
            bad.append(f"{entry['id']} ({src['file']}:{src['path']}): registry default differs from the file value")
    return bad


def test_yaml_registry_defaults_equal_the_file_values(registry):
    mismatches = _yaml_default_mismatches(registry)
    assert not mismatches, "registry `default` differs from the yaml it documents:\n" + "\n".join(mismatches)


def test_the_default_comparison_catches_a_wrong_default(registry):
    broken = copy.deepcopy(registry)
    entry = next(e for e in broken["settings"] if e["id"] == "ops.batch_recovery")
    entry["default"] = 99
    assert any(m.startswith("ops.batch_recovery") for m in _yaml_default_mismatches(broken))


# ── T-1193: trading-relevant code constants cannot escape the registry ─────────────────────────────────────────

def test_every_code_constant_in_scope_is_classified(registry):
    problems = so.code_constant_problems(registry)
    assert not problems, "code constants not covered by settings_registry.yaml code_constants:\n" + "\n".join(problems)


def test_the_named_trading_constants_are_trading_values(registry):
    by_key = {(e["file"], e.get("name")): e for e in registry["code_constants"]["constants"] if e.get("name")}
    for key in [("core/collector/rules.py", "NARROW_RISK_ATR"), ("core/collector/rules.py", "WIDE_RISK_ATR"),
                ("core/ideas/ideas/evidence.py", "COST_BAND_R"), ("core/ideas/ideas/vix_context.py", "MIN_SESSIONS"),
                ("core/collector/variants.py", "MIN_VERDICT_N"),
                ("core/collector/validation.py", "CI_LEVEL")]:
        assert by_key[key]["class"] == "TRADING_VALUE", key


def _guard_fixture(tmp_path, source: str) -> tuple:
    root = tmp_path / "repo"
    (root / "core" / "pkg" / "tests").mkdir(parents=True)
    (root / "core" / "pkg" / "rules.py").write_text(source, encoding="utf-8")
    (root / "core" / "pkg" / "tests" / "test_x.py").write_text("IGNORED_IN_TESTS = 5\n", encoding="utf-8")
    registry = {"code_constants": {"scope": ["core/pkg"], "constants": [
        {"file": "core/pkg/rules.py", "name": "STOP_ATR", "class": "TRADING_VALUE", "value": 1.5, "status": "UNCALIBRATED",
         "meaning": "stop distance"},
        {"file": "core/pkg/rules.py", "class": "OPERATIONS", "names": ["TIMEOUT_S"], "reason": "plumbing"}]}}
    return root, registry


def test_the_code_guard_catches_an_unclassified_trading_constant(tmp_path):
    root, registry = _guard_fixture(tmp_path, "STOP_ATR = 1.5\nTIMEOUT_S = 2.0\nlower = 3\nNAME = 'x'\n")
    assert so.code_constant_problems(registry, root) == []
    (root / "core" / "pkg" / "rules.py").write_text("STOP_ATR = 1.5\nTIMEOUT_S = 2.0\nTARGETS_R = (1.0, 2.0)\n", encoding="utf-8")
    problems = so.code_constant_problems(registry, root)
    assert len(problems) == 1 and "TARGETS_R" in problems[0] and "unclassified" in problems[0]


def test_the_code_guard_catches_a_silently_changed_trading_value(tmp_path):
    root, registry = _guard_fixture(tmp_path, "STOP_ATR = 2.0\nTIMEOUT_S = 2.0\n")
    assert any("differs from the code" in p for p in so.code_constant_problems(registry, root))


def test_a_validated_by_fit_constant_needs_its_fit_evidence(tmp_path):
    """T-3010: VALIDATED_BY_FIT is an allowed status (it was "bad status" before) only with fit evidence that holds:
    the pre-registration hashes to its sha256 (LF line ends), the holdout ledger has its row, the value matches."""
    import hashlib
    import json
    root, registry = _guard_fixture(tmp_path, "STOP_ATR = 1.5\nTIMEOUT_S = 2.0\n")
    (root / "core" / "backtest" / "studies").mkdir(parents=True)
    pre = root / "core" / "backtest" / "studies" / "t9_preregistration.json"
    pre.write_bytes(b'{"fit": "stop"}\r\n')                       # a CRLF checkout of an LF-committed file
    sha = hashlib.sha256(b'{"fit": "stop"}\n').hexdigest()
    (root / "core" / "backtest" / "holdout_spent.jsonl").write_text(
        json.dumps({"digest": sha[:16], "prereg_file": pre.name, "spent_at": "2026-11-05"}) + "\n", encoding="utf-8")
    entry = registry["code_constants"]["constants"][0]
    entry["status"] = "VALIDATED_BY_FIT"
    assert any("needs fit_evidence" in p for p in so.code_constant_problems(registry, root))
    entry["fit_evidence"] = {"prereg": "core/backtest/studies/t9_preregistration.json", "prereg_sha256": sha,
                             "report": "local-data/reviews/x.txt", "holdout_digest": sha[:16],
                             "sessions": {"development": 40, "holdout": 12}, "value": 1.5, "fit_date": "2026-11-06"}
    assert so.code_constant_problems(registry, root) == []
    (root / "core" / "backtest" / "holdout_spent.jsonl").write_text("", encoding="utf-8")
    assert any("holdout not read once" in p for p in so.code_constant_problems(registry, root))


def test_the_code_guard_reports_stale_entries_and_unsourced_validated_values(tmp_path):
    root, registry = _guard_fixture(tmp_path, "STOP_ATR = 1.5\n")
    assert any("TIMEOUT_S" in p and "stale" in p for p in so.code_constant_problems(registry, root))
    root, registry = _guard_fixture(tmp_path / "b", "STOP_ATR = 1.5\nTIMEOUT_S = 2.0\n")
    registry["code_constants"]["constants"][0]["status"] = "VALIDATED"
    assert any("evidence" in p for p in so.code_constant_problems(registry, root))
