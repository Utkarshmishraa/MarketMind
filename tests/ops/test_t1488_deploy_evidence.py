"""T-1488: a deploy needs gate or hotfix evidence, and every deploy path writes the record.

Root cause (23 Oct, local-data/plugin-reviews/engineering-2026-10-23.md): `mm deploy <sha>` and `Run-Docker -Ref` never
read local-data/gate-logs, so fee655e6, 8baf7fe5, 70e010b4, 10936704 and 942b5d5f reached live with no gate log; and
only mm wrote deploy-log.tsv, so Run-Docker's own deploys left no row. Now `mm deploy` refuses a commit without a passed
gate log (one service: or a passed hotfix check; `-NoGate '<reason>'` is recorded), `mm rollback` goes only to a
smoke-passed commit, and mm and Run-Docker both append deploy-log.tsv rows with the lane and the evidence through the
one writer in deploy/docker/DeployEvidence.ps1. The behaviour (fixture gate logs, hotfix log, mm itself with
MM_EVIDENCE_ONLY_ROOT so nothing can deploy) is deploy/docker/tests/Test-DeployEvidence.ps1, run here on Windows.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
RUN = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
EVIDENCE = (DOCKER / "DeployEvidence.ps1").read_text(encoding="utf-8-sig")


def _branch(name: str, nxt: str) -> str:
    return MM[MM.index(f"    '{name}' {{"):MM.index(f"    '{nxt}' {{")]


def test_mm_deploy_checks_the_evidence_before_anything_runs():
    deploy = _branch("deploy", "rollback")
    check = deploy.index("Get-MmDeployEvidence -LocalData $localData")
    assert check < deploy.index("if (-not $ev.Allowed) { Say $ev.Message; exit 2 }") < deploy.index("DeployWithSmoke")
    # tests stop before the clock matters (an app deploy); T-2123: `deploy collector` asks the freeze first, no override
    assert re.search(r"EvidenceOnly \$ev\s+if \(MarketHours\) \{ Say \"refused: full deploys", deploy)
    collector = deploy[deploy.index("if ($collector) {\n            # T-2123"):]
    assert collector.index("Get-CollectorDeployHold") < collector.index("EvidenceOnly $ev") < collector.index("DeployCollector")
    assert "-NoGate needs a reason" in deploy and "Lane = 'no-gate'" in deploy


def test_mm_rollback_only_to_a_smoke_passed_commit():
    rollback = _branch("rollback", "hotfix")
    dry = rollback.index("if ($dry) {")
    good = rollback.index("Test-MmGoodSha -LocalData $localData")
    assert dry < good < rollback.index("DeployWithSmoke $sha $service -Reuse")   # -DryRun changes nothing, no check


def test_the_gate_evidence_is_the_line_run_gate_keeps():
    gate = (ROOT / "scripts" / "run-gate.sh").read_text(encoding="utf-8")
    assert 'out="$REPO/local-data/gate-logs/$sha"' in gate and 'log="$SHM/gate-$sha.log"' in gate
    assert 'echo "EXIT=$rc" >>"$log"' in gate
    release = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
    assert 'echo "RELEASE GATE PASSED for $sha' in release
    assert "gate-logs\\$sha8\\gate-$sha8.log" in EVIDENCE and "'^RELEASE GATE PASSED for ([0-9a-f]{7,40})\\b'" in EVIDENCE


def test_every_deploy_path_writes_the_one_record():
    assert "Add-MmDeployRecord -LocalData $localData" in MM
    for lane in ("$script:Lane = \"deploy/$($ev.Lane)\"", "$script:Lane = 'rollback'", "$script:Lane = 'hotfix'", "'auto-rollback'"):
        assert lane in MM, lane
    start = RUN.index("if ($env:MM_SMOKE_BY_CALLER -ne '1') {")
    direct = RUN[start:RUN.index("} finally {", start)]
    assert "Add-MmDeployRecord -LocalData $LocalData" in direct and "-Lane $DeployLane -Evidence $DeployEvidence" in direct
    assert "Add-Content" not in MM.split("function Record", 1)[1].split("function ", 1)[0]   # no second writer


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell.exe"), reason="Windows PowerShell test")
def test_powershell_behaviour():
    out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                          str(DOCKER / "tests" / "Test-DeployEvidence.ps1")], capture_output=True, text=True, timeout=300)
    assert out.returncode == 0 and "deploy evidence: PASSED" in out.stdout, out.stdout + out.stderr
