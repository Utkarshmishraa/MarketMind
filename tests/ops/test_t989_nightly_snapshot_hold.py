"""T-989: Windows runs a missed 04:30 snapshot task when the laptop wakes. Started inside 08:45-15:45 IST on a trading
day the snapshot is skipped (logged to nightly.jsonl, exit 0) so the next night takes it. The behaviour (fixed clock,
window edges, holiday, weekend, fail-safe calendar) is tested on Windows by
deploy/docker/tests/Test-NightlySnapshotHold.ps1; this checks the wiring on any platform."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NIGHTLY = ROOT / "deploy" / "docker" / "Nightly-Snapshot.ps1"


def _code() -> str:
    return NIGHTLY.read_text(encoding="utf-8-sig").split("#>", 1)[1]   # without the help block


def test_the_market_hours_hold_runs_before_any_snapshot_work():
    code = _code()
    hold = code.index("T-989: market-hours hold")
    assert hold < code.index("-Action snapshot -NoBuild") and hold < code.index("$before = @(Get-ChildItem")
    block = code[hold:code.index("$before = @(Get-ChildItem")]
    assert "[TimeSpan]'08:45'" in block and "[TimeSpan]'15:45'" in block
    assert "-ge [TimeSpan]'08:45'" in block and "-lt [TimeSpan]'15:45'" in block   # [08:45, 15:45)
    assert "AddMinutes(330)" in block                                              # IST = UTC+05:30, no DST
    assert "event = 'skipped'" in block and "Add-Content -LiteralPath $log" in block and "exit 0" in block


def test_trading_days_come_from_the_market_calendar_and_fail_safe():
    code = _code()
    assert "mia\\config\\market_calendar.json" in code
    assert (ROOT / "mia" / "config" / "market_calendar.json").is_file()
    block = code[code.index("T-989: market-hours hold"):code.index("$before = @(Get-ChildItem")]
    assert "$calendar.holidays" in block and "[int]$calendar.year -ne $ist.Year" in block
    assert block.count("every weekday counts") == 2            # other year and unreadable calendar: weekdays count
    assert "Saturday" in block and "Sunday" in block


def test_the_hold_never_touches_snapshots_and_has_a_windows_test():
    code = _code()
    for word in ("Remove-Item", "Move-Item", "Rename-Item", "Set-Content", "Clear-Content"):
        assert word not in code, word
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-NightlySnapshotHold.ps1").is_file()
