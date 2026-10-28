"""User 8 Oct 2026 (development phase): pushes to develop run the quick dev gate (architecture lane + syntax). T-2123
(owner 28-29 Oct 2026): the release gate is the change-impact gate; main pushes and DEV_GATE_TESTS=1 run it."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = (ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")
DEV = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")


def test_main_runs_the_change_impact_gate_and_develop_the_quick_one():
    assert 'grep -q " refs/heads/main " && full=1' in HOOK
    assert "gate impact-gate.sh" in HOOK and "gate dev-gate.sh" in HOOK and "gate release-gate.sh" not in HOOK
    assert "release-gate-passed" in HOOK and "dev-gate-passed" in HOOK
    assert "--no-verify" not in HOOK.replace("Never bypass with --no-verify", "")


def test_dev_gate_tests_the_exported_commit_and_hands_tested_runs_to_the_one_runner():
    assert 'archive "$sha"' in DEV
    assert 'bash "$WORK/src/scripts/impact-gate.sh" "$sha"' in DEV
    # T-2123: no second per-area suite table here (the change-impact selection is the one)
    for gone in ("run_sharded", "orchestrator/tests", "vitest run", "node --test"):
        assert gone not in DEV, gone


def test_promotion_reminder_after_10_commits():
    assert '-ge 10 ] && echo "pre-push: develop is' in HOOK
    assert "promote-main.sh" not in HOOK          # retired with the WSL `marketmind update` deploy (T-1204)


def test_develop_runs_syntax_checks_only_by_default():
    assert 'DEV_GATE_TESTS:-0' in DEV and "syntax only" in DEV
    assert DEV.index('"${DEV_GATE_TESTS:-0}" = 1') < DEV.index("syntax only")


def test_workflow_docs_match_default_and_opt_in_dev_gate_modes():
    process = (ROOT / "docs" / "PROCESS.md").read_text(encoding="utf-8")
    assert "DEV_GATE_TESTS=1" in process
    assert "syntax checks only" in process
    assert "change-impact" in process
