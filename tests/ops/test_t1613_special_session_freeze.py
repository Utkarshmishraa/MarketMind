"""T-1613: the change-freeze guards hold a special session's own span (Muhurat Sun 8 Nov 2026: 14:05-15:50 IST).

Before, every guard used weekday + holiday list only, so a Sunday Muhurat session was never frozen.
Python: scripts/market_hours_guard.py (release gate and run-docker.sh) through mm_policy.special_session_span.
Windows: deploy/docker/MarketHoursHold.ps1 Get-MarketHoursHold / Get-ChangeFreezeHold (run when pwsh is available).
"""
import importlib.util
import os
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


policy = _load("mm_policy_t1613", ROOT / "scripts" / "mm_policy.py")
guard = _load("mh_guard_t1613", ROOT / "scripts" / "market_hours_guard.py")
CALENDAR = ROOT / "mia" / "config" / "market_calendar.json"


def ist(text: str) -> datetime:
    return datetime.fromisoformat(f"{text}+05:30")


@pytest.mark.parametrize("clock,held", [("10:00", False), ("14:04", False), ("14:05", True), ("15:49", True),
                                        ("15:50", False)])
def test_gate_guard_holds_the_muhurat_span(clock, held):
    got, why = guard.hold(ist(f"2026-11-08T{clock}:00"), CALENDAR)
    assert got is held, why
    assert "special session 14:05-15:50" in why


def test_guard_command_refuses_inside_the_muhurat_span():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GATE_IN_SESSION")}
    script = str(ROOT / "scripts" / "market_hours_guard.py")
    inside = subprocess.run([sys.executable, script, "--held"], env={**env, "MM_NOW": "2026-11-08T14:30:00+05:30"},
                            capture_output=True, text=True, timeout=60)
    outside = subprocess.run([sys.executable, script, "--held"], env={**env, "MM_NOW": "2026-11-08T16:00:00+05:30"},
                             capture_output=True, text=True, timeout=60)
    assert (inside.returncode, outside.returncode) == (0, 1), (inside.stderr, outside.stderr)


def test_regular_days_keep_the_ops_conf_window():
    conf = policy.load_conf(root=ROOT)
    assert guard.hold(ist("2026-11-09T08:20:00"), CALENDAR)[0] is True        # Monday, inside 08:15-15:45
    assert guard.hold(ist("2026-11-07T12:00:00"), CALENDAR)[0] is False       # Saturday
    assert policy.is_trading_day(date(2026, 11, 8), conf, ROOT) is True
    assert policy.is_trading_day(date(2026, 11, 7), conf, ROOT) is False
    assert policy.special_session_span(date(2026, 11, 9), ROOT) is None


def test_windows_hold_reads_the_special_session_span():
    hold = ROOT / "deploy" / "docker" / "MarketHoursHold.ps1"
    text = hold.read_text(encoding="utf-8")
    assert "session_schedule.yaml" in text and "session_span" in text and "Get-SpecialSessionSpan" in text
    exe = shutil.which("pwsh")   # Windows PowerShell from WSL would get Linux paths
    if exe is None:
        pytest.skip("PowerShell not available here; the source check above still runs")
    for clock, held in (("2026-11-08T14:04:00+05:30", "False"), ("2026-11-08T14:05:00+05:30", "True"),
                        ("2026-11-08T15:49:00+05:30", "True"), ("2026-11-08T15:50:00+05:30", "False")):
        script = f". '{hold}'; (Get-ChangeFreezeHold -Now '{clock}').Held"
        r = subprocess.run([exe, "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
        assert r.stdout.strip() == held, (clock, r.stdout, r.stderr)
