"""T-1487 / T-3802: one in-session deploy rule.

Root cause kept (23 Oct, local-data/plugin-reviews/engineering-2026-10-23.md): fee655e6 went live at 11:06 through
`Run-Docker.ps1 -Service ideas`, which inside market hours only printed a yellow notice, with no gate log. T-3802 (owner
17 Nov 2026: "Only collector deployment should be blocked in market hours"): inside the session hold Run-Docker restarts
named app services with the evidence of any deploy (a passed gate of the commit, DeployEvidence.ps1) or as a reuse
rollback to a smoke-passed commit; market-data only with the owner's reason; -AllowInSession needs -Reason. The hotfix
lane's own check (hotfix-check.sh, its evidence folder) is retired. The behaviour is tested by the PowerShell tests
(Test-DeployEvidence.ps1, Test-RunDockerCaptureHold.ps1); the wiring on any platform.
"""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
RUN = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
EVIDENCE = (DOCKER / "DeployEvidence.ps1").read_text(encoding="utf-8-sig")


def _hold_block() -> str:
    return RUN[RUN.index("T-1130: market data capture keeps running"):RUN.index("# T-897")]


def test_the_hold_is_the_session_window_and_runs_the_one_rule():
    block = _hold_block()
    assert "$hold = Get-DeployHold -Now $Now" in block   # owner 11 Dec 2026: the ops.conf window, lifted by DEPLOY_SESSION_HOLD=0
    assert "Get-MmInSessionDecision" in block and "if (-not $decision.Allowed) { throw $decision.Message }" in block
    assert "-AllowInSession:$AllowInSession" in block and "-Reason $Reason" in block
    assert block.index("Get-DeployHold") < block.index("Get-MmInSessionDecision")
    # a whole-stack up/build/down stays refused (it would restart market-data and recreate every container)
    assert "'down' refused" in block and "a whole-stack '$Action' refused" in block


def test_the_rule_is_the_gate_never_a_notice_and_never_the_retired_hotfix_check():
    rule = EVIDENCE[EVIDENCE.index("function Get-MmInSessionDecision"):EVIDENCE.index("function Get-MmDeployEvidence")]
    assert "Get-MmGateEvidence -LocalData $LocalData -FullSha $FullSha" in rule
    assert "Get-MmServices -Kind session-restart" in rule and "Get-MmServices -Kind session-reason" in rule
    assert "HotfixEvidence" not in rule and "HotfixEvidence" not in RUN and "HotfixEvidence" not in MM
    assert not (ROOT / "scripts" / "hotfix-check.sh").exists()
    assert ". (Join-Path $PSScriptRoot 'DeployEvidence.ps1')" in RUN       # one rule, not a copy
