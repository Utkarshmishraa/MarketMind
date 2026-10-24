"""T-1130 (owner 20 Oct 2026: "keeping other systems running so we don't lose market data at any cost"): during the
session Run-Docker never rebuilds or restarts the market-data capture. The behaviour (fixed clocks, edges, holiday,
weekend, override) is tested on Windows by deploy/docker/tests/Test-RunDockerCaptureHold.ps1; this checks the wiring."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")


def test_the_capture_hold_runs_before_the_lock_and_any_build():
    hold = RUN.index("T-1130: market data capture keeps running")
    assert hold < RUN.index("Enter-RunDockerLock") < RUN.index("git -C $repoRoot archive")
    block = RUN[hold:RUN.index("# T-897")]
    assert "Get-ChangeFreezeHold -Now $Now" in block   # the one hold rule, holiday-aware (T-1521: ops.conf window)
    assert "$CaptureServices = Get-MmServices -Kind capture" in block   # T-1495: services.json
    for refusal in ("'down' refused", "a full '$Action' refused", "capture market data and are not rebuilt"):
        assert refusal in block
    assert "-not $AllowInSession" in block


def test_the_runner_never_hotfixes_capture_and_its_behaviour_test_exists():
    # T-1253: the runner's one-service path goes through hotfix-check.sh, whose rules (scripts/hotfix_plan.py) refuse the
    # capture services; Run-Docker keeps its own market-hours hold underneath (Test-RunDockerCaptureHold.ps1)
    assert "scripts/hotfix-check.sh" in MM
    plan = (ROOT / "scripts" / "hotfix_plan.py").read_text(encoding="utf-8")
    assert 'CAPTURE = tuple(s["name"] for s in _SERVICES if s["capture"])' in plan   # T-1495: services.json
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-RunDockerCaptureHold.ps1").is_file()
