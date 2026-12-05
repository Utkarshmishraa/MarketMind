"""T-1241 (owner 22 Oct 2026: "how we can enforce the rules going forward so no future changes can revert it"): the
governance files exist and say what the guards enforce, and the dev gate runs the architecture lane on every push
within its time budget.

Branch protection (the owner as sole required reviewer, no auto-merge) is a GitHub repository setting the owner
switches on; CODEOWNERS only takes effect once main requires code-owner review."""
from __future__ import annotations

import importlib.util
import os
import re
import time

from .index import ROOT, build
import pytest

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

GITHUB = ROOT / ".github"
DEV_GATE = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")
# T-1704: the lane is the whole guard manifest now (~20 s on 6 processes, 24 Oct); the lead allowed 60 s, enforced.
BUDGET_S = 60
INDEX_BUDGET_S = 10   # one code-index build (unchanged: it was BUDGET_S / 2 of the old 20 s lane)


def test_codeowners_makes_the_owner_the_reviewer_of_everything():
    lines = [l.strip() for l in (GITHUB / "CODEOWNERS").read_text(encoding="utf-8").splitlines()
             if l.strip() and not l.lstrip().startswith("#")]
    assert lines == ["* @Utkarshmishraa"]


def test_pr_template_asks_for_each_rule():
    text = (GITHUB / "pull_request_template.md").read_text(encoding="utf-8")
    boxes = re.findall(r"^- \[ \] \*\*(.+?):\*\*", text, re.M)
    assert boxes[:4] == ["One owner", "No new copy", "Citations", "No order path, no auto-promotion"], boxes
    for phrase in ("docs/architecture/owners.yaml", "tests/ops/architecture", "primary source", "place_order",
                   "## Gate result"):
        assert phrase in text, phrase


def test_owner_guide_and_agents_carry_the_enforcement_rule():
    for name in ("owner.md", "AGENTS.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        rules = text[text.index("Non-negotiable rules"):]
        assert "docs/architecture/owners.yaml" in rules, name
        assert "primary-source citation" in rules, name
        assert "never be weakened" in rules, name


def test_dev_gate_runs_the_architecture_lane_on_every_push_within_budget():
    # T-1704: the lane runs the whole guard manifest (tests/guards.txt) through scripts/guards.sh
    lane = DEV_GATE.index('bash "$WORK/src/scripts/guards.sh" "$WORK/src"')
    assert lane < DEV_GATE.index('bash "$WORK/src/scripts/syntax-check.sh"'), "the lane must run before the syntax-only exit"
    # T-2123: DEV_GATE_TESTS=1 hands over to the change-impact gate, whose first step is the same manifest
    impact = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
    assert impact.index('bash "$S/scripts/guards.sh" "$S"') < impact.index("hotfix_plan.py\" impact")
    assert 'failed+=("architecture lane")' in DEV_GATE[lane:lane + 400]
    manifest = (ROOT / "tests" / "guards.txt").read_text(encoding="utf-8").split()
    for part in ("tests/ops/architecture", "core/ideas/tests/test_settings_registry.py",
                 "core/ideas/tests/test_settings_enforcement.py", "core/ideas/tests/test_t400_no_test_limits.py",
                 "tests/ops/test_t1530_one_set_per_concept.py"):   # T-1687: repo-wide guards agents' merges missed
        assert part in manifest, part
    budget = int(re.search(r'ARCH_LANE_BUDGET_S="\$\{ARCH_LANE_BUDGET_S:-(\d+)\}"', DEV_GATE).group(1))
    assert budget <= BUDGET_S
    assert '-gt "$ARCH_LANE_BUDGET_S"' in DEV_GATE and 'failed+=("architecture lane budget")' in DEV_GATE


def _lane_budget():
    spec = importlib.util.spec_from_file_location("mm_lane_budget", ROOT / "scripts" / "lane_budget.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_one_index_build_fits_well_inside_the_lane_budget():
    # T-4049 (17 Nov 2026: failed under a backtest rebuild's load, passed alone): judged at rest, the one rule of
    # scripts/lane_budget.py; a fixed calibration beside the build says how much slower the machine is now
    lb = _lane_budget()
    procs = min(8, os.cpu_count() or 1)   # the build's own pool size (index.build)
    before = lb.calibrate(procs)
    started = time.monotonic()
    idx = build(ROOT)
    seconds = time.monotonic() - started
    after = lb.calibrate(procs)
    assert len(idx.py) > 400 and len(idx.js) > 100
    factor, _ = lb.slowdown((before + after) / 2, f"index-{procs}")
    ok, line = lb.judge("one code-index build", seconds, INDEX_BUDGET_S, factor)
    assert ok, line
