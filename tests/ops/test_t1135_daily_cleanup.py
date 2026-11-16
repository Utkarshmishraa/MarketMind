"""T-1135 (owner 20 Oct: daily cleanup; 'delete old docker images which is taking gb of size'): what the daily cleanup
may remove, and what it never touches."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (ROOT / "deploy" / "docker" / "Daily-Cleanup.ps1").read_text(encoding="utf-8-sig")


def test_images_in_use_are_never_removed_and_only_marketmind_images_are_candidates():
    block = SCRIPT[SCRIPT.index("# 1b."):SCRIPT.index("# 2. build contexts")]
    assert "docker ps -a --format '{{.Image}}'" in block and "if ($inUse -contains $ref" in block   # running or stopped
    assert "$tag -like 'gate-*'" in block and "marketmind-local" not in SCRIPT   # T-1575: the 20 Oct name's cleanup is retired
    assert "($imgRepo -like 'marketmind/*' -and $old)" in block and "KeepImageHours" in SCRIPT and "AddHours(-$KeepImageHours)" in SCRIPT
    # 20 Oct bug: the image loop overwrote $repo (the checkout folder), so the log landed in .\python\local-data
    assert "$repo," not in block and "$repo =" not in block
    assert "python" not in block.replace("Base images (python:*)", "")   # base images are never named for removal


def test_market_data_and_databases_are_never_touched_and_market_hours_are_skipped():
    for forbidden in ("Remove-Item -LiteralPath $repo", "orchestrator-state", "insight-session", "archive-outbox", ".sqlite"):
        assert forbidden not in SCRIPT
    assert "Get-MarketHoursHold" in SCRIPT and "if ($inSession -and -not $Force)" in SCRIPT


def test_docker_volumes_are_never_pruned():
    # T-946: the live databases are named volumes and look unused while the stack is stopped (deploy, storage move)
    body = SCRIPT[SCRIPT.index("#>") + 2:]   # after the help block, which names the forbidden commands
    body = " ".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))
    for forbidden in ("volume prune", "volume rm", "system prune", "--volumes"):
        assert forbidden not in body, forbidden


def test_one_off_containers_go_but_the_stack_containers_stay_and_a_running_gate_is_never_pruned_under():
    # T-1575: the production project name comes from deploy/docker/environments.json
    assert '& docker container prune -f --filter "label!=com.docker.compose.project=$prodProject"' in SCRIPT
    assert "$prodProject = (Get-MmEnvironment prod).name" in SCRIPT
    assert "pgrep -f 'release-gate.sh'" in SCRIPT and "if ($gateRunning -and -not $Force)" in SCRIPT


def test_owner_22_oct_limits_and_a_second_nightly_run():
    assert "[int]$KeepImageHours = 2," in SCRIPT and "KeepImageDays" not in SCRIPT and "[int]$KeepCacheGB = 0," in SCRIPT
    installer = (ROOT / "deploy" / "docker" / "Install-DailyCleanup.ps1").read_text(encoding="utf-8-sig")
    assert "[string]$AtNight = '23:30'" in installer and "-Clock $AtNight" in installer


def test_running_image_ids_come_from_inspect_and_prod_tags_always_stay():
    """Live 23 Oct dry run: {{.ImageID}} is not a 'docker ps' field (empty list), so the commit tag of the running
    ideas image and ai:prod were listed for removal."""
    assert "{{.ImageID}}" not in SCRIPT.replace("'docker ps --format {{.ImageID}}' is not", "")
    assert "docker inspect --format '{{.Image}}' $ids" in SCRIPT
    assert "if ($tag -eq 'prod') { continue }" in SCRIPT


def test_build_cache_prune_uses_the_docker_29_flag_and_reports_failure():
    """Docker 29 removed --keep-storage; the old call failed silently with its output discarded (cache stayed 17 GB)."""
    cache = (ROOT / "deploy" / "docker" / "BuildCache.ps1").read_text(encoding="utf-8-sig")
    assert "@('--max-used-space', \"${KeepGB}gb\")" in cache and "--keep-storage" not in SCRIPT + cache
    assert "WARN: build cache prune failed" in cache and "Invoke-MmBuildCacheTrim -KeepGB $KeepCacheGB" in SCRIPT


def test_t2315_one_cache_cap_everywhere_and_no_all_unused_prune():
    """Owner 29 Oct / 1 Nov: one cap, never 'all unused' (keeps the pip/npm caches). The trim's dead 'all unused'
    branch and the manual command's old 6 GB figure went with it; a cap always applies. Owner 16 Nov 2026: the cap is
    4 GB (was 10), kept once in deploy/ops.conf BUILD_CACHE_KEEP_GB (the cleanup's 0 means: read it)."""
    cache = (ROOT / "deploy" / "docker" / "BuildCache.ps1").read_text(encoding="utf-8-sig")
    code = "\n".join(line for line in cache.splitlines() if not line.lstrip().startswith("#"))
    assert "all unused" not in code.replace("never 'all unused'", "")   # no branch and no step label for it
    assert "[int]$KeepGB = 4" in cache and "[int]$KeepCacheGB = 0," in SCRIPT
    assert "Get-MmOpsNumber -Key 'BUILD_CACHE_KEEP_GB' -Default 4" in SCRIPT
    commands = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
    prunes = [line for line in commands.splitlines() if line.startswith("docker builder prune")]
    assert prunes == ["docker builder prune -f --max-used-space 4gb"]


def test_t1083_the_cleanup_records_dockers_numbers_read_only():
    """T-1083: the daily cleanup (16:30 + 23:30) already trims the build cache, images and leftovers; what was missing
    is the record of Docker's state for the morning: build cache, images, volumes, VM memory and the disk file's gap
    (deploy/docker/tests/Test-DockerFootprint.ps1 tests the numbers)."""
    assert "$docker = Get-MmDockerFootprint -Image 'marketmind/ideas:prod'" in SCRIPT
    assert "docker = $docker;" in SCRIPT and SCRIPT.index("# 7. T-1083") < SCRIPT.index("$after = @{C = FreeGB 'C'")
    helper = (ROOT / "deploy" / "docker" / "DockerFootprint.ps1").read_text(encoding="utf-8-sig")
    code = " ".join(l for l in helper[helper.index("#>"):].splitlines() if not l.lstrip().startswith("#"))
    for forbidden in ("prune", " rm ", "rmi", "Optimize-VHD", "diskpart", "wsl --shutdown", "Remove-Item", "--privileged"):
        assert forbidden not in code, forbidden                     # measures only; compaction stays an owner step
    assert "docker run --rm --network none $Image cat /proc/meminfo" in helper
