"""T-989: Windows runs a missed 04:30 snapshot task when the laptop wakes. Started inside 08:45-15:45 IST on a trading
day the snapshot is skipped (logged to nightly.jsonl, exit 0) so the next night takes it. The behaviour (fixed clock,
window edges, holiday, weekend, fail-safe calendar) is tested on Windows by
deploy/docker/tests/Test-NightlySnapshotHold.ps1; this checks the wiring on any platform."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NIGHTLY = ROOT / "deploy" / "docker" / "Nightly-Snapshot.ps1"


def _code() -> str:
    return NIGHTLY.read_text(encoding="utf-8-sig").split("#>", 1)[1]   # without the help block


HOLD = ROOT / "deploy" / "docker" / "MarketHoursHold.ps1"
RETENTION = ROOT / "deploy" / "docker" / "Snapshot-Retention.ps1"


def _hold_rule() -> str:
    return HOLD.read_text(encoding="utf-8-sig").split("#>", 1)[1]


def test_the_market_hours_hold_runs_before_any_snapshot_work():
    code = _code()
    hold = code.index("T-989: market-hours hold")
    assert hold < code.index("-Action snapshot -NoBuild") and hold < code.index("$before = @(Get-ChildItem")
    block = code[hold:code.index("$before = @(Get-ChildItem")]
    # T-1003: the window itself lives in the one shared rule; the snapshot calls it and skips when held
    assert ". (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')" in block and "Get-MarketHoursHold" in block
    assert "if ($hold.Held)" in block
    assert "event = 'skipped'" in block and "Add-Content -LiteralPath $log" in block and "exit 0" in block
    rule = _hold_rule()
    # [08:45, 15:45) by default; T-946 lets a caller pass another window (-Start/-End), the snapshot passes none
    assert "[string]$Start = '08:45', [string]$End = '15:45'" in rule
    assert "-ge [TimeSpan]$Start" in rule and "-lt [TimeSpan]$End" in rule
    assert "-Start" not in block and "-End" not in block
    assert "AddMinutes(330)" in rule                                           # IST = UTC+05:30, no DST


def test_trading_days_come_from_the_market_calendar_and_fail_safe():
    code = _code()
    assert "mia\config\market_calendar.json" in code
    assert (ROOT / "mia" / "config" / "market_calendar.json").is_file()
    rule = _hold_rule()
    assert "$calendar.holidays" in rule and "[int]$calendar.year -ne $ist.Year" in rule
    assert rule.count("every weekday counts") == 2            # other year and unreadable calendar: weekdays count
    assert "Saturday" in rule and "Sunday" in rule


def test_the_backup_cleanup_uses_the_same_rule_before_it_deletes_anything():
    # T-1003: one rule for both maintenance steps (R-110); the cleanup checks it before taking the lock or deleting
    code = RETENTION.read_text(encoding="utf-8-sig").split("#>", 1)[1]
    hold = code.index("Get-MarketHoursHold")
    assert hold < code.index("Enter-RunDockerLock -Action 'snapshot-retention'")
    assert "if ($hold.Held)" in code and "event = 'skipped'" in code
    assert "[TimeSpan]'08:45'" not in code                    # no second copy of the window


def test_the_hold_never_touches_snapshots_and_has_a_windows_test():
    code = _code()
    for word in ("Remove-Item", "Move-Item", "Rename-Item", "Set-Content", "Clear-Content"):
        assert word not in code, word
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-NightlySnapshotHold.ps1").is_file()
