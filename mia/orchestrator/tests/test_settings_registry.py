"""R-091 completeness guard: nobody has to remember the settings, because a setting cannot exist unexplained.

Every leaf key of mia/config/*.yaml, mia/replay_lab/settings.yaml and deploy/ops.conf must be covered by an entry of
mia/config/settings_registry.yaml or by an `ignored` pattern WITH a reason, and every registry path must exist.
If this test fails after you added a setting: add an entry to the registry (label, meaning, unit, range, risk_class,
status, decided_by, how_to_change) or, for plumbing nobody needs to remember, an `ignored` rule with a reason.
"""
from __future__ import annotations

import copy

import pytest

from orchestrator import settings_overview as so


@pytest.fixture(scope="module")
def registry() -> dict:
    return so.load_registry()


def test_every_setting_is_registered_or_ignored_with_a_reason(registry):
    missing = so.uncovered(registry)
    assert not missing, ("settings nobody explained (add to mia/config/settings_registry.yaml): "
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
    assert {"capital_base", "last_entry", "engine_mode", "risk_gate", "backtest_gate", "trading_mode"} <= set(tags)
    assert not {"one_r", "daily_budget", "max_trades", "no_trade_window", "forwarding"} & set(tags)   # T-1183


def test_secret_entries_carry_no_value_or_default(registry):
    secrets = [e for e in registry["settings"] if (e.get("source") or {}).get("secret")]
    assert secrets, "expected at least one secret entry (Kite)"
    for entry in secrets:
        assert entry.get("default") in (None, "")
        assert entry["source"]["kind"] == "env"


def test_the_guard_catches_an_unregistered_new_key(registry, tmp_path):
    root = tmp_path / "repo"
    (root / "mia" / "config").mkdir(parents=True)
    (root / "mia" / "config" / "risk.yaml").write_text("trading:\n  max_trades_per_day: 2\n  brand_new_limit: 9\n", encoding="utf-8")
    small = {"settings": [{"source": {"kind": "yaml", "file": "mia/config/risk.yaml", "path": "trading.max_trades_per_day"}}],
             "ignored": []}
    assert so.uncovered(small, root) == [("mia/config/risk.yaml", "trading.brand_new_limit")]
    small["ignored"] = [{"file": "mia/config/risk.yaml", "pattern": "trading.brand_*", "reason": "test"}]
    assert so.uncovered(small, root) == []


def test_the_guard_catches_a_registry_path_that_does_not_exist(registry):
    broken = copy.deepcopy(registry)
    broken["settings"][0]["source"]["path"] = "trading.no_such_key"
    problems = so.registry_problems(broken)
    assert any("no_such_key" in p for p in problems)


def test_a_stale_ignore_rule_is_reported(registry):
    stale = copy.deepcopy(registry)
    stale["ignored"].append({"file": "mia/config/risk.yaml", "pattern": "nothing.*", "reason": "stale"})
    assert any("matches no key" in p for p in so.registry_problems(stale))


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
