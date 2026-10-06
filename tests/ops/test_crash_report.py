"""T-350 crash report: static guarantees (read-only, no secrets) and bash syntax of the WSL collector."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SH = ROOT / "scripts/crash_report_wsl.sh"
PS = ROOT / "scripts/Collect-CrashReport.ps1"


def test_cmd_launcher_is_crlf_and_points_at_script():
    raw = (ROOT / "Crash-Report.cmd").read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    assert b"Collect-CrashReport.ps1" in raw


def test_menu_entry_registered():
    tools = (ROOT / "scripts/MarketMind-Tools.ps1").read_text(encoding="utf-8")
    assert "'crash'" in tools and "Crash-Report.cmd" in tools


def test_wsl_script_is_lf_and_syntax_ok():
    raw = SH.read_bytes()
    assert b"\r" not in raw
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not available")
    r = subprocess.run([bash, "-n", str(SH)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_collectors_are_read_only():
    body = SH.read_text(encoding="utf-8") + PS.read_text(encoding="utf-8")
    forbidden = (
        r"systemctl\s+(restart|stop|start|reload|enable|disable|kill)",
        r"wsl(\.exe)?\s+(--shutdown|--update|--terminate)",
        r"Restart-Computer|Stop-Service|Start-Service|Set-Content\s+-Path\s+\$env:USERPROFILE",
        r"\brm\s+-|\n\s*kill\s|ollama\s+(stop|rm|pull)",
        r"place_order|modify_order|cancel_order",
        r"(Get-Content|cat|source|\. )\s*\S*\.env",
    )
    for pat in forbidden:
        assert not re.search(pat, body), pat


def test_script_prints_expected_sections_and_redacts():
    body = SH.read_text(encoding="utf-8")
    for sec in ("uptime", "free", "oom", "failed", "units", "journal_errors", "watchdog", "top_rss", "ollama", "orchestrator_health"):
        assert f"sec {sec}" in body
    assert "redact" in body


@pytest.mark.skipif(not shutil.which("bash"), reason="bash not available")
def test_wsl_script_runs_and_never_fails():
    r = subprocess.run([shutil.which("bash"), str(SH)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0
    assert "## uptime" in r.stdout and "## units" in r.stdout
