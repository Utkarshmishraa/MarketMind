"""T-3378 (board review 12 Nov 2026, F4: "a failed-gate SHA reached deploy", b15ac7c0 05:20, auto rollback 05:39).

Validated 14 Nov: the 05:20 deploy carried b15ac7c0's PASSED change-impact log; the FAILED log the review read was the
nightly full suite, written over it at 05:36 (fixed by T-3322: gate-logs/nightly-<sha8>). The gap left: a deploy took a
same-tree commit's passed log (T-1707) even when THIS commit's own gate log said FAILED. Now this exact commit's own
verdict stands; the same-tree rule applies only to a commit with no verdict of its own (the develop -> main merge).
The behaviour (fixture repository and gate logs) is deploy/docker/tests/Test-DeployEvidence.ps1, run by the gate's
Windows script lane; this checks the order of the rule and that every deploy path uses it. No Docker, no PowerShell."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = (ROOT / "deploy" / "docker" / "DeployEvidence.ps1").read_text(encoding="utf-8-sig")
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
CASES = (ROOT / "deploy" / "docker" / "tests" / "Test-DeployEvidence.ps1").read_text(encoding="utf-8-sig")


def _function(src: str, name: str) -> str:
    start = src.index(f"function {name} {{")
    return src[start:src.index("\nfunction ", start + 1)]


def test_the_own_verdict_is_read_before_any_same_tree_log():
    gate = _function(EVIDENCE, "Get-MmGateEvidence")
    own_pass = gate.index("if ($gate -and (Test-MmShaPrefix $gate.Sha $FullSha)) { return $own }")
    own_fail = gate.index("if (Test-MmOwnGateFailed -Log $own -FullSha $FullSha) { return '' }")
    tree = gate.index("Resolve-MmTree -Repo $Repo -Ref $FullSha")
    assert own_pass < own_fail < tree


def test_a_failed_verdict_is_a_failed_line_or_a_pass_without_exit_zero():
    fn = _function(EVIDENCE, "Test-MmOwnGateFailed")
    assert "'^RELEASE GATE (PASSED|FAILED) for ([0-9a-f]{7,40})\\b'" in fn and "Test-MmShaPrefix $Matches[2] $FullSha" in fn
    assert "return -not (Read-MmPassedGateLog -Log $Log)" in fn
    assert "if (-not (Test-Path -LiteralPath $Log)) { return $false }" in fn   # no log of its own: the T-1707 rule


def test_deploy_and_release_take_the_one_rule_and_the_hotfix_lane_keeps_its_own():
    deploy = MM[MM.index("    'deploy' {"):MM.index("    'release' {")]
    release = MM[MM.index("    'release' {"):MM.index("    'rollback' {")]
    assert "Get-MmDeployEvidence -LocalData $localData -FullSha $full" in deploy
    assert "Get-MmDeployEvidence -LocalData $localData -FullSha $full" in release
    dep = _function(EVIDENCE, "Get-MmDeployEvidence")
    assert dep.index("Get-MmGateEvidence") < dep.index("Get-MmHotfixEvidence")   # one service: the hotfix check as before


def test_the_behaviour_cases_are_in_the_windows_script_lane():
    for case in ("T-3378: its own gate FAILED: refused although a same-tree commit passed",
                 "T-3378: its own PASSED line with a non-zero EXIT: refused",
                 "T-3378: no own log, a passed log of the same tree: allowed (T-1707 unchanged)",
                 "T-3378: the same-tree commit with its own pass: allowed"):
        assert case in CASES, case
    lane = (ROOT / "scripts" / "win-script-tests.sh").read_text(encoding="utf-8")
    assert "Test-DeployEvidence.ps1" in lane
