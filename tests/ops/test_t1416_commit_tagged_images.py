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
    assert "& docker @dockerArgs @buildProfile build @buildServices" in build              # builds only when not reused
    assert "Save-MmShaTags -Services $buildServices -Sha8 $sha8" in build             # and then tags :<sha8>
    # T-2633: production builds only the images whose inputs changed since the commit each service runs
    assert build.index("Restore-MmUnchangedImages") < build.index("build @buildServices")
    assert "$buildServices = @($imageServices | Where-Object { $_ -notin $same.Reused })" in build
    assert "Get-MmUpArgs" in up and "@('up', '--detach', '--no-build')" in HELPER       # start never builds (T-2508)


def test_retag_is_all_or_nothing_and_the_dry_run_changes_nothing():
    restore = HELPER.split("function Restore-MmShaImages", 1)[1].split("function Save-MmShaTags", 1)[0]
    assert restore.index("Test-MmShaImages") < restore.index("docker tag")             # checks every tag first
    dry = RUNNER.split("if ($DryRun) {", 1)[1].split("return", 1)[0]
    assert "Test-MmShaImages" in dry and "docker tag" not in dry and "compose" not in dry
    assert RUNNER.index("if ($DryRun) {") < RUNNER.index("Enter-RunDockerLock")        # before the lock and the context


def test_mm_rollback_and_the_smoke_rollback_reuse_the_images():
    # T-2442: failed smoke -> the desired stack before it (per commit), from the commit-tagged images, no build
    assert "Deploy $g.Sha8 $svcArg -Reuse" in MM
    assert "if ($Reuse) { $a += '-ReuseImages' }" in MM
    assert "'rollback' {" in MM and "DeployWithSmoke $sha $service -Reuse" in MM
    # T-2123: one writer of the rollback history: the post-deploy check (the browser smoke is on demand only)
    check = (ROOT / "scripts" / "post_deploy_check.py").read_text(encoding="utf-8")
    smoke = (ROOT / "scripts" / "post-deploy-smoke.sh").read_text(encoding="utf-8")
    assert '"good-history.txt"' in check and 'hist="$DIR/good-history.txt"' not in smoke and "Add-MmGoodSha" not in MM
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
    assert body.index("RunningShaMismatch $sha $service $aiWasRunning") < body.index("PostDeployCheck $sha $service $stamp $aiWasRunning")
    assert body.index("$aiWasRunning = Test-MmAiRunning") < body.index("Deploy $sha $service")   # read before the up
    assert "if ($mismatch) { Say \"NOT DEPLOYED" in body
    # T-1550: the same coverage rule as Run-Docker, and the image compared by content (platform manifest), not index id
    check = mm[mm.index("function RunningShaMismatch"):mm.index("function DeployWithSmoke")]
    assert "Get-MmDeployServices -AllServices $KnownServices" in check and "Get-MmShaMismatch" in check
    assert "docker image inspect -f '{{.Id}}'" not in check
    mismatch = HELPER.split("function Get-MmShaMismatch", 1)[1].split("function Get-MmKeepShas", 1)[0]
    assert "Get-MmImageContentId \"marketmind/${svc}:$Sha8\"" in mismatch and "is not running" in mismatch
    content = HELPER.split("function Get-MmImageContentId", 1)[1].split("function Test-MmAiRunning", 1)[0]
    assert "image inspect --platform $platform" in content
