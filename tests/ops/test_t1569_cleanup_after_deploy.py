"""T-1569 (owner, 24 Oct 2026: "docker images keep getting accumulated, do cleanup on every deploy"): a good deploy runs
the daily cleanup (Daily-Cleanup.ps1 keeps running and rollback images, never touches volumes, skips in market hours
and while a gate runs). A failed deploy or rollback does not clean up, so its evidence and images stay."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")
CLEANUP = (ROOT / "deploy" / "docker" / "Daily-Cleanup.ps1").read_text(encoding="utf-8-sig")


def _success_branch() -> str:
    start = MM.index('"DEPLOYED, smoke passed')
    return MM[start:MM.index("return 0", start)]


def test_a_good_deploy_runs_the_cleanup():
    assert "Daily-Cleanup.ps1" in _success_branch()


def test_after_a_good_deploy_only_one_rollback_commit_is_kept():
    # owner 24 Oct: "still seeing duplicated images" - keep the running images + one earlier good commit (history counts the deployed one first, so 2), no age grace
    assert "-KeepRollbackShas 2" in _success_branch() and "-KeepImageHours 0" in _success_branch()


def test_the_gate_builds_no_images_so_it_leaves_nothing_to_clean():
    # root cause 23 Oct: gate image builds piled up (19.9 GB cache). Owner 24 Oct 2026: the gate builds no image at all
    # (scripts/docker_context_check.py instead), so `mm gate` runs only the gate and no post-gate image cleanup
    gate = MM[MM.index("'gate' {"):MM.index("'precheck'")]
    assert "run-gate.sh" in gate and "Daily-Cleanup.ps1" not in gate
    release_gate = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
    assert "compose --project-name" not in release_gate and "docker_context_check.py" in release_gate


def test_dev_down_removes_only_dev_images():
    dev = MM[MM.index("'dev' {"):MM.index("'ai' {")]
    assert "docker rmi" in dev and ":dev$" in dev and "-Action', $act" in dev


def test_a_failed_deploy_does_not_clean_up():
    failed = MM[MM.index('"SMOKE FAILED'):MM.index("ROLLBACK after")]
    assert "Daily-Cleanup" not in failed


def test_the_cleanup_never_prunes_volumes_and_keeps_rollback_images():
    code = [l for l in CLEANUP.splitlines() if "& docker" in l or "docker " in l and "$removed" not in l and not l.lstrip().startswith("#")]
    assert not [l for l in code if "volume" in l.lower() and "prune" in l.lower()], code
    assert "KeepRollbackShas" in CLEANUP and "last-good.txt" in CLEANUP


def test_the_build_cache_is_trimmed_after_the_image_removals_and_reports_what_it_measured():
    """Live 24 Oct (387f5b60): cache 7.1 GB against the 4 GB cap while the cleanup printed "trimmed to 4 GB". Root cause:
    BuildKit's --max-used-space counts only private records (3.6 GB); records shared with images were left out, and
    the line printed the target, not a measurement."""
    assert "trimmed to ${KeepCacheGB}" not in CLEANUP
    assert CLEANUP.index("# 1b.") < CLEANUP.index("Invoke-MmBuildCacheTrim") < CLEANUP.index("# 2. build contexts")
    cache = (ROOT / "deploy" / "docker" / "BuildCache.ps1").read_text(encoding="utf-8-sig")
    assert "docker system df --format" in cache and "measured" in cache


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell.exe"), reason="Windows PowerShell test")
def test_stubbed_build_cache_trim():
    ps = ROOT / "deploy" / "docker" / "tests" / "Test-BuildCache.ps1"
    out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps)],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and "PASSED" in out.stdout, out.stdout + out.stderr
