"""T-1613: the change-freeze guards hold a special session's own span (Muhurat Sun 8 Nov 2026: 14:05-15:50 IST).

Before, all three guards used weekday + holiday list only, so a Sunday Muhurat session was never frozen.
Python guards: scripts/mm_policy.py freeze_state (deploys) and scripts/market_hours_guard.py (gate / precheck).
Windows guard: deploy/docker/MarketHoursHold.ps1 (run by PowerShell when it is available).
"""
import importlib.util
import shutil
import subprocess
from datetime import datetime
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


@pytest.mark.parametrize("clock,state", [("10:00", "RELEASE"), ("14:04", "RELEASE"), ("14:05", "FROZEN"),
                                         ("15:50", "FROZEN"), ("15:51", "RELEASE")])
def test_deploy_freeze_holds_the_muhurat_span(clock, state):
    conf = policy.load_conf(root=ROOT)
    got = policy.freeze_state(ist(f"2026-11-08T{clock}:00"), conf, ROOT)
    assert got["state"] == state, got
    if state == "FROZEN":
        assert "14:05-15:50" in got["message"]


def test_regular_days_keep_the_policy_window():
    conf = policy.load_conf(root=ROOT)
    assert policy.freeze_state(ist("2026-11-09T08:20:00"), conf, ROOT)["state"] == "FROZEN"    # Monday 08:15-15:45
    assert policy.freeze_state(ist("2026-11-07T12:00:00"), conf, ROOT)["state"] == "OPEN"      # Saturday
    assert guard.hold(ist("2026-11-07T12:00:00"), CALENDAR)[0] is False
    assert policy.is_trading_day(datetime(2026, 11, 8).date(), conf, ROOT) is True


def test_windows_hold_reads_the_special_session_span(tmp_path):
    exe = shutil.which("pwsh")   # Windows PowerShell from WSL would get Linux paths
    hold = ROOT / "deploy" / "docker" / "MarketHoursHold.ps1"
    text = hold.read_text(encoding="utf-8")
    assert "session_schedule.yaml" in text and "session_span" in text
    if exe is None:
        pytest.skip("PowerShell not available here; the source check above still runs")
    for clock, held in (("2026-11-08T14:04:00+05:30", "False"), ("2026-11-08T14:05:00+05:30", "True"),
                        ("2026-11-08T15:49:00+05:30", "True"), ("2026-11-08T15:50:00+05:30", "False")):
        script = (f". '{hold}'; (Get-MarketHoursHold -Now '{clock}' -CalendarFile '{CALENDAR}' "
                  f"-Start '08:15' -End '15:45').Held")
        r = subprocess.run([exe, "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
        assert r.stdout.strip() == held, (clock, r.stdout, r.stderr)
