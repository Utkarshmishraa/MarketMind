"""T-1130 (owner 20 Oct 2026: "keeping other systems running so we don't lose market data at any cost"): during the
session Run-Docker never restarts the market-data capture as a side effect (T-3802: only with the owner's reason) and
never the collector. The behaviour (fixed clocks, edges, holiday,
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
    # T-3802: a whole stack never restarts in session (market-data would); the named services are decided by the one
    # rule (market-data only with the owner's reason, DeployEvidence.ps1); the collector is refused above (feed-up)
    for refusal in ("'down' refused", "a whole-stack '$Action' refused", "Get-MmInSessionDecision"):
        assert refusal in block
    assert "-not $AllowInSession" in block


def test_mm_never_restarts_market_data_or_the_collector_as_a_side_effect_and_its_behaviour_test_exists():
    # T-3802: in session mm deploy / rollback restart only what the session plan says (scripts/hotfix_plan.py session:
    # market-data waits without -OwnerReason, the collector always waits); Run-Docker keeps its own hold underneath
    assert "'session', '--repo', $repo, '--sha', $full" in MM
    plan = (ROOT / "scripts" / "hotfix_plan.py").read_text(encoding="utf-8")
    assert 'CAPTURE = tuple(s["name"] for s in _SERVICES if s["capture"])' in plan   # T-1495: services.json
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-RunDockerCaptureHold.ps1").is_file()
