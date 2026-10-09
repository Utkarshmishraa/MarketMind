"""User 9 Oct 2026: launching MarketMind opens only the MIA dashboard; AIAD (:3100) is linked from it, not opened."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_launch_does_not_open_aiad_in_the_browser():
    for name in ("Start-MarketMind.ps1", "MarketMind-Shared.ps1"):
        src = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        assert "Start-Process 'http://127.0.0.1:3100/'" not in src, name
        assert "Start-Process 'http://127.0.0.1:3000/dashboard'" in src, name
