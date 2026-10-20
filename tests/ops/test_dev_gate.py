"""User 8 Oct 2026 (development phase): pushes to develop run the quick dev gate (changed areas only); main, which the
live machine deploys, keeps the full release gate."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = (ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")
DEV = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")


def test_main_runs_the_full_gate_and_develop_the_quick_one():
    assert 'grep -q " refs/heads/main " && full=1' in HOOK
    assert "gate release-gate.sh" in HOOK and "gate dev-gate.sh" in HOOK
    assert "release-gate-passed" in HOOK and "dev-gate-passed" in HOOK
    assert "--no-verify" not in HOOK.replace("Never bypass with --no-verify", "")


def test_dev_gate_tests_the_exported_commit_by_changed_area():
    assert 'archive "$sha"' in DEV
    for area in ("orchestrator/tests", "trade_tracker/tests", "signal_engine/tests", "vitest run", "tests/ops",
                 'node --test tests/', "aiad"):
        assert area in DEV
    assert "nothing to test (docs or other files only)" in DEV
    assert "main still needs the full release gate" in DEV


def test_promotion_rule_after_10_commits_or_a_major_feature():
    promote = (ROOT / "scripts" / "promote-main.sh").read_text(encoding="utf-8")
    assert "origin/main..origin/develop" in promote and 'refs/heads/main' in promote and "marketmind update" in promote
    assert "ls-remote origin refs/heads/main" in promote          # deploy only what GitHub's main has
    assert '-ge 10 ] && echo "pre-push: develop is' in HOOK


def test_develop_runs_syntax_checks_only_by_default():
    assert 'DEV_GATE_TESTS:-0' in DEV and "syntax only" in DEV
    assert DEV.index("syntax only") < DEV.index('run_sharded "orchestrator"')   # 20 Oct: sharded orchestrator run


def test_workflow_docs_match_default_and_opt_in_dev_gate_modes():
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    process = (ROOT / "docs" / "PROCESS.md").read_text(encoding="utf-8")
    for doc in (claude, process):
        assert "DEV_GATE_TESTS=1" in doc
        assert "syntax checks only" in doc
        assert "full release gate" in doc
