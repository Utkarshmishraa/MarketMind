"""T-343 one launcher: the MarketMind icon registers everything; the desktop keeps four icons; one shared implementation."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_launcher_and_update_share_one_ensure_function():
    ops = text("scripts/MarketMind-Ops.ps1")
    assert "function Invoke-MmEnsureRegistrations" in ops
    assert "Invoke-MmEnsureRegistrations" in text("scripts/Start-MarketMind.ps1")
    update = text("scripts/Update-MarketMind.ps1")
    assert "Invoke-MmEnsureRegistrations" in update
    # exactly one implementation: the update no longer runs the installers itself
    assert "Install-DesktopLauncher.ps1" not in update and "Install-StudySchedule.ps1" not in update


def test_ensure_never_blocks_and_respects_the_freeze_window():
    ops = text("scripts/MarketMind-Ops.ps1").split("function Invoke-MmEnsureRegistrations", 1)[1]
    assert ops.count("catch {") >= 4  # every step try/caught
    assert "Get-MmFreeze" in ops and "FROZEN" in ops
    assert "post-update --check" in ops and "launch.log" in text("scripts/MarketMind-Ops.ps1")
    launcher = text("scripts/Start-MarketMind.ps1")
    blk = launcher.split("Registrations (icons", 1)[1].split("R-095", 1)[0]
    assert "Stop-WithError" not in blk and "catch" in blk


def test_desktop_set_is_small_and_old_cmds_stay():
    inst = text("scripts/Install-DesktopLauncher.ps1")
    for icon in ("MarketMind Update", "MarketMind Repair", "MarketMind Tools"):
        assert f"'{icon}'" in inst
    assert "Remove-MmStaleShortcuts" in inst
    for cmd in ("Morning-Check", "Study-MarketMind-Session", "Enable-LAN-Access", "Disable-LAN-Access", "Load-FNO-Ban-List",
                "Signal-Engine-Mode", "Status-MarketMind", "Build-MarketMind-Data", "Run-Fault-Drills", "Export-MarketMind-Session",
                "Import-MarketMind-Session"):
        assert (ROOT / f"{cmd}.cmd").exists(), cmd
        assert f"{cmd}.cmd" in text("scripts/MarketMind-Tools.ps1")
    for retired in ("Enable-" + "Phone-Access.cmd", "Disable-" + "Phone-Access.cmd"):
        assert not (ROOT / retired).exists(), retired
        assert retired not in text("scripts/MarketMind-Tools.ps1")


def test_tools_launcher_is_crlf_and_documented():
    raw = (ROOT / "MarketMind-Tools.cmd").read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    assert "## One launcher" in text("docs/OPERATIONS.md")
    assert (ROOT / "docs/designs/T-343-single-launcher.md").exists()
