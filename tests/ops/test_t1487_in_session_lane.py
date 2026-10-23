"""T-1487: one in-session deploy lane.

Root cause (23 Oct, local-data/plugin-reviews/engineering-2026-10-23.md): fee655e6 was REFUSED by `mm hotfix` at 10:56
and went live at 11:06 through `Run-Docker.ps1 -Service decisions`, which inside market hours only printed a yellow
notice; the freeze was a written rule the scripts did not enforce. Now Run-Docker, in the change freeze 08:15-15:45 IST,
starts one service only with the hotfix check's PASSED evidence for that SHA and service (mm hotfix passes it), or as a
reuse rollback to a smoke-passed commit; -AllowInSession needs -Reason. The behaviour is tested by the PowerShell
tests (run here on Windows); the wiring on any platform.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
RUN = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
EVIDENCE = (DOCKER / "DeployEvidence.ps1").read_text(encoding="utf-8-sig")
WINDOWS = os.name == "nt" and shutil.which("powershell.exe")


def _hold_block() -> str:
    return RUN[RUN.index("T-1130: market data capture keeps running"):RUN.index("# T-897")]


def test_the_hold_is_the_change_freeze_and_runs_the_one_lane_rule():
    block = _hold_block()
    assert "$hold = Get-ChangeFreezeHold -Now $Now" in block   # T-1521: the ops.conf freeze, not the 08:45 default
    assert "Get-MmInSessionDecision" in block and "if (-not $decision.Allowed) { throw $decision.Message }" in block
    # the old path: a one-service up in session only printed a notice and went on
    assert "hotfix of $($Service -join ', ') only; capture services keep running" not in block
    # the override no longer skips the hold: it is decided inside it (needs a reason)
    assert "-AllowInSession:$AllowInSession -Reason $Reason" in block
    assert block.index("Get-ChangeFreezeHold") < block.index("Get-MmInSessionDecision")


def test_mm_hotfix_passes_its_evidence_and_the_rule_reads_the_passed_line():
    hotfix = MM[MM.index("'hotfix' {"):MM.index("'dev' {")]
    assert "DeployWithSmoke $sha $service $pages -HotfixEvidence $evidence" in hotfix
    assert "if ($HotfixEvidence) { $a += @('-HotfixEvidence', $HotfixEvidence) }" in MM
    check = (ROOT / "scripts" / "hotfix-check.sh").read_text(encoding="utf-8")
    assert 'say "HOTFIX CHECK PASSED for ${SHA:0:8} ($SERVICE)' in check     # the line the rule matches
    assert '"HOTFIX CHECK PASSED for $($FullSha.Substring(0, 8)) ($Service)"' in EVIDENCE
    assert ". (Join-Path $PSScriptRoot 'DeployEvidence.ps1')" in RUN       # one rule, not a copy


@pytest.mark.skipif(not WINDOWS, reason="Windows PowerShell test")
def test_powershell_behaviour():
    # the lane rule's own cases (hotfix evidence, rollback, reason) are in Test-DeployEvidence.ps1 (test_t1488_*)
    out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                          str(DOCKER / "tests" / "Test-RunDockerCaptureHold.ps1")],
                         capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "FAIL" not in out.stdout, out.stdout
