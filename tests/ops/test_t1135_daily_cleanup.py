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
