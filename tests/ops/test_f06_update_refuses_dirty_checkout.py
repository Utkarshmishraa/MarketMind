"""F-06 (re-review 9 Oct 2026): Update must never stash / hard-reset the shared checkout while it holds uncommitted
tracked changes; it refuses before the stash path."""
from pathlib import Path

SRC = (Path(__file__).resolve().parents[2] / "scripts" / "Update-MarketMind.ps1").read_text(encoding="utf-8")


def test_update_checks_for_uncommitted_changes_before_stash_and_reset():
    guard = SRC.index("status --porcelain --untracked-files=no")
    assert guard < SRC.index("stash push -u") < SRC.index("reset --hard")
    block = SRC[guard:SRC.index("stash push -u")]
    assert "Done 1" in block and "did not stash or reset" in block
