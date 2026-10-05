"""The "Everything is a script" contract (user, 5 Oct 2026): every operational step is automatic or one Windows icon."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ICONS = {  # icon name -> (.cmd at the repo root, what it runs)
    "Status MarketMind": ("Status-MarketMind.cmd", "marketmind overview"),
    "Build MarketMind Data": ("Build-MarketMind-Data.cmd", "scripts\\Build-MarketMindData.ps1"),
    "Load F&O Ban List": ("Load-FNO-Ban-List.cmd", "scripts\\Load-BanList.ps1"),
    "Signal Engine Mode": ("Signal-Engine-Mode.cmd", "scripts\\Set-SignalEngineMode.ps1"),
    "Run Fault Drills": ("Run-Fault-Drills.cmd", "scripts\\Run-FaultDrills.ps1"),
}
NEW_SHELLS = ["post-update.sh", "ensure-archive.sh"]


def text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_operations_guide_has_the_audit_table():
    ops = text("docs/OPERATIONS.md")
    assert "## Everything is a script" in ops
    section = ops.split("## Everything is a script", 1)[1]
    for icon in ICONS:
        assert icon in section, icon
    for needle in ("marketmind perms fix", "marketmind data bootstrap", "systemctl start mia-insight-archive",
                   "fault-drill", "ban-list", "engine mode", "Update MarketMind"):
        assert needle in section, needle


@pytest.mark.parametrize("icon,spec", ICONS.items())
def test_every_icon_has_a_crlf_cmd_and_is_offered_by_the_tools_menu(icon, spec):
    cmd, runs = spec
    raw = (ROOT / cmd).read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b""), f"{cmd} must use CRLF only"
    assert runs.encode() in raw
    # T-343: the per-task icons moved into the MarketMind Tools menu; the desktop keeps only four icons.
    assert cmd in text("scripts/MarketMind-Tools.ps1")
    assert f"'{icon}'" not in text("scripts/Install-DesktopLauncher.ps1")


@pytest.mark.parametrize("ps1", ["Build-MarketMindData", "Run-FaultDrills", "Set-SignalEngineMode", "Load-BanList", "MarketMind-Ops", "MarketMind-Tools"])
def test_new_powershell_scripts_follow_the_5_1_conventions(ps1):
    src = text(f"scripts/{ps1}.ps1")
    assert "&&" not in src and "||" not in src, "PowerShell 5.1 has no && / ||"
    assert src.isascii(), "non-ASCII breaks Windows PowerShell 5.1 without a BOM"


def test_freeze_policy_comes_from_ops_conf_not_from_the_scripts():
    drills = text("scripts/Run-FaultDrills.ps1")
    assert "FREEZE_END" in drills and not re.search(r"\d\d:\d\d", drills.split("#>", 1)[1].replace("HH:mm", ""))
    for name in ("Build-MarketMindData", "Set-SignalEngineMode"):
        src = text(f"scripts/{name}.ps1")
        assert "Invoke-MmFreezeGate" in src and not re.search(r"'\d\d:\d\d'", src), name


def test_fault_drills_need_the_typed_word_on_a_live_machine_and_never_override_the_trading_day_rule():
    src = text("scripts/Run-FaultDrills.ps1")
    assert "DRILL" in src and "Test-MmLiveMachine" in src and "Test-MmTradingDay" in src and "--i-know" in src
    assert "[switch]$Force" not in src


def test_build_data_checks_the_kite_login_and_refuses_in_the_freeze():
    src = text("scripts/Build-MarketMindData.ps1")
    assert "Get-MmKiteLogin" in src and "Invoke-MmFreezeGate" in src and "data bootstrap --now" in src


def test_submit_needs_the_typed_word_in_the_chooser():
    src = text("scripts/Set-SignalEngineMode.ps1")
    assert "-cne 'SUBMIT'" in src and "'--confirm', 'SUBMIT'" in src


def test_update_ends_with_post_update_and_the_morning_summary():
    src = text("scripts/Update-MarketMind.ps1")
    assert "marketmind post-update" in src and "marketmind go-no-go --any-machine --no-log" in src and "What to do next" in src
    assert src.index("marketmind post-update") < src.index("go-no-go --any-machine") < src.index("UPDATE MARKETMIND: OK")


def test_session_export_starts_the_archive_itself():
    assert "ensure-archive.sh" in text("scripts/marketmind.sh")
    assert "systemctl start mia-insight-archive" not in text("scripts/session_transfer.py")


@pytest.mark.parametrize("name", NEW_SHELLS + ["marketmind.sh", "install-suite.sh"])
def test_shell_scripts_parse(name):
    try:
        r = subprocess.run(["bash", "-n", str(ROOT / "scripts" / name)], capture_output=True, text=True, timeout=30)
    except OSError:
        pytest.skip("bash not available")
    assert r.returncode == 0, r.stderr


def test_post_update_covers_every_timer_and_step():
    sh = text("scripts/post-update.sh")
    for needle in ("mia-ban-list.timer", "marketmind-session-bundle.timer", "marketmind-watchdog.timer", "mia-insight-archive.timer",
                   "runtime-perms.sh", "journald-conf --install", "install-signal-engine-optional.sh", "POST-UPDATE: OK"):
        assert needle in sh, needle


def test_hints_no_longer_tell_the_user_to_type_wsl_commands():
    for rel in ("scripts/verify.py", "scripts/go_no_go.py"):
        src = text(rel)
        assert "marketmind data bootstrap" not in src and "wsl -u root" not in src, rel
