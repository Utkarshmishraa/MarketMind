"""T-549: WSL instance restarted ~26 times 13:52-14:41 on 9 Oct 2026 in market hours.

Evidence (live laptop, %LOCALAPPDATA%\\MarketMind\\wsl-watchdog.log and the journal): every 2 minutes the Windows
watchdog found WSL not running, started it with a keep-alive that was a child process of its own scheduled task, the
services answered ~13 s later, the task ended, the keep-alive died with it and Ubuntu terminated again (journal:
"systemd[1]: Startup finished" at 13:52, 13:54, ... 14:40). Inside WSL nothing reported the restarts.

Fixes, each test fails on the old scripts:
- the Windows watchdog starts the owner's persistent keep-alive logon task (WMI-created process as fallback), never
  a child process of its own task;
- scripts/watchdog.sh raises a 'wsl-instance restarted' incident on the first run of a new instance in the session.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "scripts" / "watchdog-lib.sh"

needs_bash = pytest.mark.skipif(not shutil.which("bash") or not Path("/bin/date").exists(),
                                reason="needs bash (run in WSL)")


def text(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _restarted(marker: Path, age: str) -> int:
    script = f'. "{LIB.as_posix()}"; instance_restarted "{marker.as_posix()}" "{age}"'
    return subprocess.run(["bash", "-c", script], env={"PATH": "/usr/bin:/bin", "SUITE_DIR": ROOT.as_posix()},
                          timeout=30).returncode


@needs_bash
def test_new_instance_is_reported_once(tmp_path):
    marker = tmp_path / "run" / "marketmind" / "instance-started"
    assert _restarted(marker, "45") == 0          # /run emptied by the restart, systemd up 45 s
    assert marker.exists()
    assert _restarted(marker, "105") == 1         # the next minute: same instance, quiet


@needs_bash
def test_first_run_after_deploy_on_a_long_running_instance_is_quiet(tmp_path):
    marker = tmp_path / "instance-started"
    assert _restarted(marker, "29880") == 1       # marker never written yet, but systemd has run for 8 h
    assert marker.exists()


@needs_bash
def test_unknown_pid1_age_is_not_reported(tmp_path):
    assert _restarted(tmp_path / "instance-started", "") == 1


def test_watchdog_raises_the_incident_in_session_only_and_never_restarts_for_it():
    wd = text("scripts/watchdog.sh")
    decide = wd.index('instance_restarted "${MM_INSTANCE_MARKER:-/run/marketmind/instance-started}"')
    maint_exit = wd.index('healing paused"; exit 0')
    checks = wd.index("CHECKS=(")
    raise_at = wd.index('incident wsl-instance restarted')
    # decided before the maintenance exit (the marker is written even in maintenance), raised once CHECKS exists
    # (incident() lists the health endpoints from CHECKS under `set -u`)
    assert decide < maint_exit and checks < raise_at
    block = wd[wd.rindex("\nif ", 0, raise_at):wd.index("\nfi\n", raise_at)]
    assert '[ "$instance_new" = 1 ] && [ "$in_session" = 1 ]' in block
    assert "systemctl" not in block and "heal " not in block
    assert '"$(ps -o etimes= -p 1 2>/dev/null | tr -dc 0-9)"' in wd
    assert "[ -f /var/lib/marketmind/maintenance ] && instance_new=0" in wd


def test_windows_watchdog_keepalive_is_not_a_child_of_its_own_task():
    src = text("scripts/Watch-MarketMindWsl.ps1")
    body = src[src.index("function Invoke-MmWatchdog"):]
    start = body[body.index("if ($action -eq 'start-wsl-and-services') {"):]
    start = start[:start.index("Start-Sleep 8")]
    assert "Start-Process wsl.exe" not in start
    assert "Start-MmKeepAlive -Distro $Distro" in start
    fn = src[src.index("function Start-MmKeepAlive"):src.index("function Write-MmWatchLog")]
    assert "'MarketMind-WSL-KeepAlive', 'MarketInteliAssist-WSL'" in fn
    assert "Start-ScheduledTask -TaskName $task.TaskName" in fn
    assert "Invoke-CimMethod -ClassName Win32_Process -MethodName Create" in fn
    assert "Start-Process" not in fn
    # hard rules of the Windows watchdog still hold
    assert "--shutdown" not in fn and "--terminate" not in fn
