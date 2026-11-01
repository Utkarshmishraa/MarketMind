"""T-1419 (owner 22 Oct 2026: "weekly Docker Scout scan"): deploy/docker/Scan-Images.ps1 scans the local
marketmind/*:prod images read-only and reports per image; Install-ImageScan.ps1 registers it weekly (Sunday 10:00).
No Docker is called."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCAN = (ROOT / "deploy" / "docker" / "Scan-Images.ps1").read_text(encoding="utf-8-sig")
INSTALL = (ROOT / "deploy" / "docker" / "Install-ImageScan.ps1").read_text(encoding="utf-8-sig")
COMMANDS = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")


def _code(text: str) -> str:
    body = text[text.index("#>") + 2:]
    return "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("#"))


def test_scan_reads_only_local_images_and_changes_nothing():
    code = _code(SCAN)
    assert "\"local://$ref\"" in code                       # the local image store, never a registry lookup
    import re
    assert set(re.findall(r"& docker (\S+)", code)) == {"scout", "images"}   # the only docker commands it runs
    assert set(re.findall(r"Scout @\('(\w+)'", code)) == {"cves"}           # scout only reads CVEs
    for forbidden in ("compose", "prune"):
        assert forbidden not in code, forbidden
    # T-2345: the only deletions are its own temp folder and old trivy-* folders (deploy/docker/tests/Test-ImageScanTemp.ps1)
    removes = [l.strip() for l in code.splitlines() if "Remove-Item" in l]
    assert removes == ["Remove-Item -LiteralPath $scanTemp -Recurse -Force -ErrorAction SilentlyContinue",
                       "foreach ($d in $stale) { Remove-Item -LiteralPath $d.FullName -Recurse -Force -ErrorAction SilentlyContinue }"]
    assert "-Filter 'trivy-*'" in code
    assert "-like \"marketmind/*:${Tag}|*\"" in code and "[string]$Tag = 'prod'" in SCAN


def test_reports_per_day_and_one_line_per_image():
    code = _code(SCAN)
    assert "local-data\\image-scan" in code and "ToString('yyyy-MM-dd')" in code
    assert "scans.jsonl" in code and "summary.json" in code and "summary.txt" in code
    for sev in ("critical", "high", "medium", "low"):
        assert sev in code


def test_login_required_is_said_plainly_and_exits_0():
    code = _code(SCAN)
    assert "LOGIN_REQUIRED" in code and "if ($loginNeeded) { exit 0 }" in code
    assert "LOGIN REQUIRED: Docker Scout needs a Docker Hub sign-in" in code


def test_market_hours_and_a_running_gate_are_skipped():
    assert "Get-MarketHoursHold" in SCAN and "if ($hold.Held -and -not $Force)" in SCAN
    assert "pgrep -f 'release-gate.sh'" in SCAN


def test_installer_registers_a_weekly_sunday_10_00_task_and_has_whatif():
    assert "[CmdletBinding(SupportsShouldProcess)]" in INSTALL
    assert "[string]$At = '10:00', [string]$Day = 'Sunday'" in INSTALL
    assert "New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At (ConvertTo-HostTriggerTime -Clock $At -SameDay)" in INSTALL and "Scan-Images.ps1" in INSTALL
    assert "deploy\docker\Install-ImageScan.ps1" in COMMANDS and "deploy\docker\Scan-Images.ps1" in COMMANDS
