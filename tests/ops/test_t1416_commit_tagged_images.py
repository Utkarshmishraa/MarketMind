"""T-1416 (owner 22 Oct 2026: "commit-tagged images for instant rollback"): every image a production deploy builds is
also tagged marketmind/<service>:<sha8>; a rollback to a good commit retags those images :prod and starts them without a
build, and builds only when a tag is missing; the daily cleanup keeps the rollback images of the last good commits.
The behaviour with a stubbed docker is deploy/docker/tests/Test-DeployImages.ps1 (run here on Windows); the wiring is
checked on any platform. No Docker is called."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
RUNNER = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
HELPER = (DOCKER / "DeployImages.ps1").read_text(encoding="utf-8-sig")
CLEANUP = (DOCKER / "Daily-Cleanup.ps1").read_text(encoding="utf-8-sig")
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
COMMANDS = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
PS_TEST = DOCKER / "tests" / "Test-DeployImages.ps1"


def _up_block() -> str:
    return RUNNER.split("        'up' {", 1)[1].split("        'down' {", 1)[0]


def test_a_reused_rollback_skips_every_build_and_a_build_tags_the_commit():
    up = _up_block()
    reuse, rest = up.split("$reused = $false", 1)[1].split("if (-not $reused) {", 1)
    assert "Restore-MmShaImages -Services $imageServices -Sha8 $sha8" in reuse and "$ReuseImages" in reuse
    assert "build" not in reuse.replace("no build", "").replace("rebuilding", "")   # the reuse branch never builds
    build = rest.split("Initialize-MmDataVolumes", 1)[0]
    assert "& docker @dockerArgs @buildProfile build @Service" in build              # builds only when not reused
    assert "Save-MmShaTags -Services $imageServices -Sha8 $sha8" in build             # and then tags :<sha8>
    assert "'up', '--detach', '--no-build'" in up                                     # start never builds


def test_retag_is_all_or_nothing_and_the_dry_run_changes_nothing():
    restore = HELPER.split("function Restore-MmShaImages", 1)[1].split("function Save-MmShaTags", 1)[0]
    assert restore.index("Test-MmShaImages") < restore.index("docker tag")             # checks every tag first
    dry = RUNNER.split("if ($DryRun) {", 1)[1].split("return", 1)[0]
    assert "Test-MmShaImages" in dry and "docker tag" not in dry and "compose" not in dry
    assert RUNNER.index("if ($DryRun) {") < RUNNER.index("Enter-RunDockerLock")        # before the lock and the context


def test_mm_rollback_and_the_smoke_rollback_reuse_the_images():
    assert "Deploy $prev $service -Reuse" in MM                                        # failed smoke -> last good, no build
    assert "if ($Reuse) { $a += '-ReuseImages' }" in MM
    assert "'rollback' {" in MM and "DeployWithSmoke $sha $service '' -Reuse" in MM
    smoke = (ROOT / "scripts" / "post-deploy-smoke.sh").read_text(encoding="utf-8")
    assert "good-history.txt" in smoke and "Add-MmGoodSha" not in MM                # one writer: the smoke script
    assert "mm.ps1 rollback" in COMMANDS


def test_cleanup_keeps_the_rollback_images_regardless_of_age():
    block = CLEANUP[CLEANUP.index("# 1b."):CLEANUP.index("# 2. build contexts")]
    assert "Get-MmKeepShas" in block and "[int]$KeepRollbackShas = 3," in CLEANUP
    keep = block.index("$keepTags -contains $tag) { continue }")
    assert keep < block.index("$drop =")                                               # skipped before the age rule


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell.exe"), reason="Windows PowerShell test")
def test_stubbed_docker_behaviour():
    out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS_TEST)],
                         capture_output=True, text=True, timeout=180)
    assert out.returncode == 0 and "PASSED" in out.stdout, out.stdout + out.stderr


def test_t1422_a_deploy_never_reports_success_for_a_build_that_is_not_running():
    # 23 Oct 00:15: 'mm deploy <sha> -DryRun' took -DryRun as a service, deployed nothing and said DEPLOYED
    mm = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
    assert "if ($svc -and $svc -notin $KnownServices)" in mm and "exit 2" in mm
    body = mm[mm.index("function DeployWithSmoke"):mm.index("switch ($Command)")]
    assert body.index("RunningShaMismatch $sha $service") < body.index("Smoke $sha $stamp $pages")
    assert "if ($mismatch) { Say \"NOT DEPLOYED" in body
    check = mm[mm.index("function RunningShaMismatch"):mm.index("function DeployWithSmoke")]
    assert "docker inspect -f '{{.Image}}' $n" in check and '"marketmind/${svc}:$want"' in check
    assert "$running -ne $built" in check
