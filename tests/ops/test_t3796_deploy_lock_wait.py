"""T-3796 (17 Nov 2026): a deploy gave up after 30 min on the Run-Docker lock (T-897) the nightly snapshot held, and
scripts/mm.ps1 then started a ROLLBACK that waited on the same lock again, although nothing had changed. Now a timed-out
lock wait is "never started": Run-Docker.ps1 exits with its own code before it builds or replaces anything, and mm.ps1
does not check or roll back; it puts the desired-stack record back, writes a NOT STARTED row and says who holds the lock
(the holder's note), since when, and the command to run again; -WaitMinutes lets a deploy wait longer on purpose.
The behaviour runs on Windows in deploy/docker/tests/Test-RunDockerLock.ps1 and Test-DeployNotStarted.ps1; this checks
the wiring on any platform (each assertion fails on the old code)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
LOCK = (DOCKER / "RunDockerLock.ps1").read_text(encoding="utf-8-sig")
RD = (DOCKER / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
MM = (ROOT / "scripts" / "mm.ps1").read_text(encoding="utf-8-sig")


def _fn(text: str, name: str) -> str:
    start = min(i for i in (text.find(f"function {name}("), text.find(f"function {name} {{"), text.find(f"function {name} ("))
                if i >= 0)
    return text[start:text.index("\n}", start)]


def test_a_timed_out_wait_is_its_own_exception_and_exit_code():
    assert "$RunDockerLockTimeoutExit = 75" in LOCK
    enter = _fn(LOCK, "Enter-RunDockerLock")
    assert 'throw [System.TimeoutException]::new("T-897: $who still holds the Docker lock' in enter
    assert "was never started (nothing was changed)" in enter


def test_run_docker_exits_never_started_before_any_work():
    catch = "catch [System.TimeoutException] { Write-Host \"LOCK WAIT TIMED OUT: $($_.Exception.Message)\"; exit $RunDockerLockTimeoutExit }"
    assert catch in RD
    assert RD.index(catch) < RD.index("Could not identify the committed source revision") < RD.index("Push-Location $PSScriptRoot")


def test_every_holder_leaves_a_note_and_a_waiter_names_it():
    enter = _fn(LOCK, "Enter-RunDockerLock")
    assert "[string]$Holder = ''" in enter and "Get-RunDockerLockHolder -Name $Name" in enter
    assert "holder = $Holder; action = $Action; since = (Get-Date).ToString('o'); pid = $PID" in enter
    assert "-Holder $lockHolder" in RD and "'the nightly snapshot'" in RD
    # a test's own lock name never writes into the machine-wide folder
    assert "'^Global\\\\MarketMind-[A-Za-z]+$'" in _fn(LOCK, "Get-RunDockerLockNotePath")


def test_mm_does_not_check_or_roll_back_a_deploy_that_never_started():
    smoke = MM[MM.index("function DeployWithSmoke"):MM.index("switch ($Command)")]
    branch = smoke.index("if ($script:RunDockerExit -eq $RunDockerLockTimeoutExit) {")
    assert smoke.index("Deploy $sha $service -Reuse:$Reuse") < branch < smoke.index("$stamp = WebStamp $sha $service")
    body = smoke[branch:smoke.index("$stamp = WebStamp $sha $service")]
    assert "Set-MmDesiredStack -LocalData $localData -Restore -From $before" in body
    assert 'Record $sha $service "NOT STARTED: ' in body and "NotStarted " in body
    assert "return $RunDockerLockTimeoutExit" in body and "Deploy " not in body.replace("NotStarted", "")
    deploy = _fn(MM, "Deploy")
    assert "-ne $RunDockerLockTimeoutExit" in deploy   # no "Run-Docker FAILED" dump for a lock wait
    collector = _fn(MM, "DeployCollector")
    assert collector.index("if ($rd -eq $RunDockerLockTimeoutExit) {") < collector.index("if ($rd -ne 0) {")


def test_wait_minutes_reaches_run_docker_and_the_rerun_line():
    assert MM.index("$waitOpt = TakeOption $Rest '-WaitMinutes'") < MM.index("switch ($Command)")
    assert MM.count("if ($script:LockWaitMinutes -gt 0) { $a += @('-LockWaitMinutes', \"$($script:LockWaitMinutes)\") }") == 2
    assert "-WaitMinutes $wait" in _fn(MM, "RerunLine")
    assert "[double]$LockWaitMinutes = 0" in RD and "if ($LockWaitMinutes -gt 0) { $lockMinutes = $LockWaitMinutes }" in RD
    assert (DOCKER / "tests" / "Test-DeployNotStarted.ps1").is_file()
