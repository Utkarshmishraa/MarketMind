"""T-1135 (owner 20 Oct: daily cleanup; 'delete old docker images which is taking gb of size'): what the daily cleanup
may remove, and what it never touches."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (ROOT / "deploy" / "docker" / "Daily-Cleanup.ps1").read_text(encoding="utf-8-sig")


def test_images_in_use_are_never_removed_and_only_marketmind_images_are_candidates():
    block = SCRIPT[SCRIPT.index("# 1b."):SCRIPT.index("# 2. build contexts")]
    assert "docker ps -a --format '{{.Image}}'" in block and "if ($inUse -contains $ref" in block   # running or stopped
    assert "$imgRepo -like 'marketmind-local/*'" in block and "$tag -like 'gate-*'" in block
    assert "($imgRepo -like 'marketmind/*' -and $old)" in block and "KeepImageDays" in SCRIPT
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
    assert "docker container prune -f --filter 'label!=com.docker.compose.project=marketmind-prod'" in SCRIPT
    assert "pgrep -f 'release-gate.sh'" in SCRIPT and "if ($gateRunning -and -not $Force)" in SCRIPT


def test_owner_22_oct_limits_and_a_second_nightly_run():
    assert "[int]$KeepImageDays = 1," in SCRIPT and "[int]$KeepCacheGB = 4," in SCRIPT
    installer = (ROOT / "deploy" / "docker" / "Install-DailyCleanup.ps1").read_text(encoding="utf-8-sig")
    assert "[string]$AtNight = '23:30'" in installer and "-At $AtNight" in installer
