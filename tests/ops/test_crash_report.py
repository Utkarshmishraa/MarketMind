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
    for sec in ("uptime", "wsl_boot", "free", "oom", "failed", "units", "restarts_market_hours", "journal_errors", "watchdog",
                "top_rss", "ollama", "orchestrator_health"):
        assert f"sec {sec}" in body
    assert "redact" in body
    # T-382: the market-hours window comes from REPORT_DATE; units are read from systemd's own journal lines.
    # T-906 (SSOT-07): the window is the F&O session of that day from the session schedule (mm_policy fo-window, 15:40
    # since the closing auction), never a 09:15-15:30 literal.
    assert 'REPORT_DATE="${REPORT_DATE:-$(date +%F)}"' in body
    assert 'mm_policy.py" fo-window --date "$REPORT_DATE"' in body
    assert not re.search(r"0?9:15|15:30|15:40", body)
    assert 'journalctl --no-pager -o short-iso -u "$u" --since "$MH_START" --until "$MH_END"' in body


def test_powershell_side_runs_without_admin_and_writes_to_the_shared_folder():
    ps = PS.read_text(encoding="utf-8")
    assert "'/requests' -and -not $isAdmin" in ps            # admin-only command skipped with a note, never a failure
    assert "Get-MmSharedDir 'CrashReports'" in ps              # T-382 shared folder for both Windows accounts
    assert "No Windows crash in market hours" in ps
    assert "Service restarts during market hours" in ps
    assert "-Verb RunAs" not in ps                              # never asks for elevation


@pytest.mark.skipif(not shutil.which("bash"), reason="bash not available")
def test_restart_section_parses_fake_journal_lines():
    """The awk/sed pipeline of the restarts section turns systemd journal lines into RESTART <unit> <time> <text>."""
    body = SH.read_text(encoding="utf-8")
    start = body.index('journalctl --no-pager -o short-iso -u "$u"')
    pipeline = body[body.index("| grep -E", start): body.index("| cut -c1-200", start)].replace("\\\n", " ")
    fake = (
        "2026-10-06T11:02:14+0530 laptop systemd[1]: Stopped MIA Orchestrator.\n"
        "2026-10-06T11:02:15+0530 laptop systemd[1]: Started MIA Orchestrator.\n"
        "2026-10-06T11:02:15+0530 laptop python[123]: INFO Started the app (not a systemd line)\n"
        "2026-10-06T13:40:01+0530 laptop systemd[1]: mia-athena.service: Scheduled restart job, restart counter is at 1.\n"
        "2026-10-06T13:40:01+0530 laptop systemd[1]: mia-athena.service: Main process exited, code=killed, status=9/KILL\n"
    )
    r = subprocess.run([shutil.which("bash"), "-c", "u=mia-athena.service; cat " + pipeline], input=fake,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.strip().splitlines()
    assert len(lines) == 4, r.stdout
    assert lines[0] == "RESTART mia-athena.service 2026-10-06T11:02:14+0530 Stopped MIA Orchestrator."
    assert lines[2].startswith("RESTART mia-athena.service 2026-10-06T13:40:01+0530 mia-athena.service: Scheduled restart")
    assert "Main process exited" in lines[3]
    assert "not a systemd line" not in r.stdout


@pytest.mark.skipif(not shutil.which("bash"), reason="bash not available")
def test_wsl_script_runs_and_never_fails():
    r = subprocess.run([shutil.which("bash"), str(SH)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0
    assert "## uptime" in r.stdout and "## units" in r.stdout
