"""F-06: Update preserves shared checkout work while still deploying the pushed main release."""
from pathlib import Path

SRC = (Path(__file__).resolve().parents[2] / "scripts" / "Update-MarketMind.ps1").read_text(encoding="utf-8")


def test_dirty_shared_checkout_is_preserved_and_deployment_continues():
    guard = SRC.index("status --porcelain --untracked-files=no")
    assert guard < SRC.index("stash push -u") < SRC.index("reset --hard")
    block = SRC[guard:SRC.index("# Machines that only run MarketMind")]
    dirty_branch = block[block.index("if ($dirty.Count) {"):]
    assert "$sharedCheckoutDirty = $true" in dirty_branch
    assert "leaving all work in place" in dirty_branch
    assert "Continuing with the pushed GitHub main SHA" in dirty_branch
    assert "Done 1" not in dirty_branch
    assert "if (-not $sharedCheckoutDirty)" in SRC
    assert "marketmind update $deploySha" in SRC
