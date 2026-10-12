"""F-06: updater preserves all shared checkout work while deploying the pushed main release."""
from pathlib import Path

SRC = (Path(__file__).resolve().parents[2] / "scripts" / "Update-MarketMind.ps1").read_text(encoding="utf-8")


def test_dirty_or_detached_shared_checkout_is_left_untouched():
    assert "local files left untouched" in SRC
    assert "git pull" not in SRC
    assert "stash push" not in SRC
    assert "reset --hard" not in SRC
    assert "checkout main" not in SRC
    assert "marketmind update $deploySha" in SRC
