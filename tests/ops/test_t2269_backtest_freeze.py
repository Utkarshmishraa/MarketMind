"""T-2269 / T-3802: a change to a backtest fingerprint file is a note, in session too.

29 Oct 2026: in-session hotfixes changed files in the backtest fingerprint (gate_store.py IMPLEMENTATION_FILES), so every
Desk verdict was a version mismatch until the night rebuild, and T-2269 refused such a change in the change freeze.
T-3802 (owner 17 Nov 2026: only the collector deploy is blocked in market hours): since that morning a deploy only queues
the rebuild (a request after the morning cut-off runs in the after-close chain, core/jobs/loop.py rebuild_plan) and the
Ideas cards show the previous build's figures labelled as such, so the refusal is gone: `mm deploy` (scripts/mm.ps1 ->
hotfix_plan.py backtest, and the session plan) prints the note, any time. The one list stays gate_store.py's own."""
from __future__ import annotations

import ast
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("hotfix_plan_t2269", ROOT / "scripts/hotfix_plan.py")
hp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hp)
STORE = (ROOT / hp.GATE_STORE).read_text(encoding="utf-8")
MM = (ROOT / "scripts/mm.ps1").read_text(encoding="utf-8-sig")
LIFECYCLE = "core/ideas/ideas/lifecycle.py"
FILES = {hp.GATE_STORE: STORE}


def _store_tuple(name: str) -> tuple:
    node = next(n for n in ast.parse(STORE).body
                if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == name for t in n.targets))
    return ast.literal_eval(node.value)


def test_the_fingerprint_list_is_gate_stores_own():
    inputs = hp.backtest_inputs(lambda p: STORE if p == hp.GATE_STORE else "")
    assert inputs == ({f"core/{n}" for n in _store_tuple("IMPLEMENTATION_FILES")}
                      | {f"core/config/{n}" for n in _store_tuple("VERSIONED_CONFIG")})
    assert "core/config/ideas.yaml" in inputs and LIFECYCLE in inputs


def test_a_fingerprint_change_is_a_note_naming_the_files_and_the_after_close_rebuild():
    notes = hp.backtest_check([LIFECYCLE, "docs/x.md"], lambda p: FILES.get(p, ""))
    assert len(notes) == 1
    assert LIFECYCLE in notes[0] and "stale_check --request" in notes[0] and "after-close chain" in notes[0]
    assert "previous build" in notes[0]


def test_a_change_outside_the_fingerprint_has_no_note():
    assert hp.backtest_check(["core/ideas/ideas/policy.py"], lambda p: FILES.get(p, "")) == []


def test_mm_deploy_prints_the_note_and_never_stops_on_it():
    body = MM[MM.index("    'deploy' {"):MM.index("    'rollback' {")]
    i = body.index("[void](BacktestFingerprint $full)")
    assert i < body.index("DeployWithSmoke $pos[0]")
    assert "(BacktestFingerprint $full) -eq 3" not in MM
    fn = MM[MM.index("function BacktestFingerprint"):MM.index("function SessionPlan")]
    assert "'backtest'" in fn and "$lastGood" in fn and "--off-market" not in fn and "(MarketHours)" not in fn
    assert not re.search(r"lifecycle\.py|IMPLEMENTATION_FILES", MM)


def test_no_override_option_exists_and_no_held_flag_is_left():
    out = subprocess.run([sys.executable, str(ROOT / "scripts/hotfix_plan.py"), "backtest", "--help"],
                         capture_output=True, text=True)
    assert "override" not in out.stdout.lower() and "--force" not in out.stdout and "--off-market" not in out.stdout


@pytest.mark.usefixtures("git_sandbox")
def test_the_deploy_subcommand_reads_the_commit_diff_and_its_own_gate_store(tmp_path):
    repo = tmp_path / "r"
    (repo / "core/backtest/core").mkdir(parents=True)
    (repo / "core/ideas/ideas").mkdir(parents=True)
    (repo / hp.GATE_STORE).write_text(STORE, encoding="utf-8")
    (repo / LIFECYCLE).write_text("x = 1\n", encoding="utf-8")
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)  # noqa: E731
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    (repo / LIFECYCLE).write_text("x = 2\n", encoding="utf-8")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "change")
    run = subprocess.run([sys.executable, str(ROOT / "scripts/hotfix_plan.py"), "backtest", "--repo", str(repo),
                          "--base", "HEAD~1", "--sha", "HEAD"], capture_output=True, text=True)
    assert run.returncode == 0 and run.stdout.startswith("NOTE\t") and LIFECYCLE in run.stdout
    same = subprocess.run([sys.executable, str(ROOT / "scripts/hotfix_plan.py"), "backtest", "--repo", str(repo),
                           "--base", "HEAD", "--sha", "HEAD"], capture_output=True, text=True)
    assert same.returncode == 0 and "no backtest fingerprint file changed" in same.stdout
