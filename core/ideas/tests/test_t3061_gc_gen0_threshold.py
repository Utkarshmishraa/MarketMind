"""T-3061: the ideas service's young garbage-collection threshold is one registry setting (IDEAS_GC_GEN0_THRESHOLD,
OWNER_CHOICE 5,000 from a synthetic bench), set once at service start whatever the freeze switch says, shown in the
loop status, and anything out of range or unreadable falls back to CPython's 700 (the behaviour before). Old code:
4ae842812 hard-coded 10,000 and was reverted, so the process kept 700 with no setting at all. No real collector changes:
the setter is injected."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from ideas import gc_policy, loop_watchdog

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("env, expected", [(None, 5000), ("10000", 10000), ("700", 700), ("699", 700),
                                           ("50001", 700), ("lots", 700), (" 2000 ", 2000)])
def test_the_threshold_comes_from_the_setting_and_falls_back_to_cpythons(monkeypatch, env, expected):
    if env is None:
        monkeypatch.delenv("IDEAS_GC_GEN0_THRESHOLD", raising=False)
    else:
        monkeypatch.setenv("IDEAS_GC_GEN0_THRESHOLD", env)
    assert gc_policy.gen0_threshold() == expected


def test_start_sets_only_the_young_threshold_even_with_the_freeze_off(monkeypatch):
    monkeypatch.delenv("IDEAS_GC_GEN0_THRESHOLD", raising=False)
    monkeypatch.setenv("IDEAS_GC_FREEZE", "false")
    monkeypatch.setattr(gc_policy, "POLICY", None)
    calls = []
    real = gc_policy.apply_threshold
    monkeypatch.setattr(gc_policy, "apply_threshold",
                        lambda: real(set_threshold=lambda *a: calls.append(a), get_threshold=lambda: (700, 10, 10)))
    assert gc_policy.install(loop_watchdog.GcPauses()) is None
    assert calls == [(5000, 10, 10)]
    assert loop_watchdog.stats()["gc"]["gen0_threshold"] == 5000


def test_the_registry_row_states_the_default_and_its_label():
    registry = yaml.safe_load((ROOT / "core" / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    row = next(r for r in registry["settings"] if r["id"] == "ops.ideas_gc_gen0_threshold")
    assert row["source"]["name"] == "IDEAS_GC_GEN0_THRESHOLD"
    assert int(row["default"]) == int(gc_policy.GEN0_DEFAULT) and row["status"] == "OWNER_CHOICE"   # T-1023: an operations value, no market claim
