"""T-897: Run-Docker.ps1 takes the machine-wide lock (RunDockerLock.ps1) for every action that changes the compose
project, so a deploy can no longer cut off the nightly snapshot's restore drill (17 Oct 2026). The behaviour itself is
tested on Windows by deploy/docker/tests/Test-RunDockerLock.ps1; this checks the wiring on any platform."""
from pathlib import Path

DOCKER = Path(__file__).resolve().parents[2] / "deploy" / "docker"


def test_run_docker_takes_the_lock_for_every_mutating_action_before_any_work():
    text = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    lock_at = text.index("Enter-RunDockerLock")
    assert ". (Join-Path $PSScriptRoot 'RunDockerLock.ps1')" in text
    assert "$Action -in @('up', 'build', 'down', 'snapshot', 'ai-on', 'ai-off', 'feed-up', 'feed-down')" in text   # T-1172: AI on/off too; T-2344: the collector's rest
    assert lock_at < text.index("Push-Location $PSScriptRoot")   # before any compose call


def test_the_lock_is_bounded_and_refuses_with_a_reason():
    lock = (DOCKER / "RunDockerLock.ps1").read_text(encoding="utf-8-sig")
    assert "Global\MarketMind-RunDocker" in lock and "AbandonedMutexException" in lock
    # T-3796: the refusal is a TimeoutException (Run-Docker.ps1 exits $RunDockerLockTimeoutExit: never started)
    assert "WaitOne([TimeSpan]::FromMinutes($WaitMinutes))" in lock and 'throw [System.TimeoutException]::new("T-897:' in lock


def test_t901_run_docker_prunes_old_build_contexts():
    """R-107: the git-derived build contexts are pruned on every run (current + newest older one kept)."""
    text = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "Where-Object { $_.Name -ne $sha }" in text and "Select-Object -Skip 1" in text
    assert text.index("Select-Object -Skip 1") > text.index("Docker context source SHA does not match HEAD")


def test_r106_run_docker_can_build_exactly_the_gated_commit():
    """R-106: -Ref <sha> builds that commit's archive (the one the release gate passed), whatever HEAD is now."""
    text = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "[string]$Ref = ''" in text
    assert "$refSpec = if ($Ref) { \"$Ref^{commit}\" } else { 'HEAD' }" in text
    assert "rev-parse --verify $refSpec" in text and "rev-parse --verify HEAD" not in text


def test_behaviour_tests_never_take_the_machine_wide_lock():
    """24 Oct: the Windows behaviour tests took the real lock and failed (or waited 30 min per case) while the 04:30
    nightly snapshot held it. Run-Docker takes the lock by -LockName; the tests pass a test-only name, and the
    retention test dot-sources its script only in a child scope (its param defaults would replace the test's name)."""
    text = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert "[string]$LockName = 'Global\\MarketMind-RunDocker'" in text
    assert "Enter-RunDockerLock -Action $Action -WaitMinutes $lockMinutes -Name $LockName" in text
    hold = (DOCKER / "tests" / "Test-RunDockerCaptureHold.ps1").read_text(encoding="utf-8-sig")
    assert '$lockName = "Global\\MarketMind-RunDocker-t1130-test-$PID"' in hold and "& $rd @p @lockArgs" in hold
    retention = (DOCKER / "tests" / "Test-SnapshotRetention.ps1").read_text(encoding="utf-8-sig")
    assert "\n    . $script" not in retention and "        . $script" in retention