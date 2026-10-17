# T-897: two Run-Docker actions serialize on the machine-wide lock. Uses a test-only mutex name, so it never blocks a
# real deploy. Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-RunDockerLock.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')
$name = "Global\MarketMind-RunDocker-test-$PID"
$lockFile = (Resolve-Path (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')).Path
$holder = Start-Process powershell -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-Command',
    ". '$lockFile'; `$l = Enter-RunDockerLock -Action holder -WaitMinutes 0.05 -Name '$name'; Start-Sleep -Seconds 8")
Start-Sleep -Seconds 3   # the holder has the lock now
$failures = @()
try { $null = Enter-RunDockerLock -Action second -WaitMinutes 0.03 -Name $name; $failures += 'a second caller got the lock while the first held it' }
catch { if ($_.Exception.Message -notmatch 'T-897') { $failures += "unexpected error: $($_.Exception.Message)" } }
$third = $null
try { $third = Enter-RunDockerLock -Action third -WaitMinutes 0.5 -Name $name } catch { $failures += "a waiting caller did not get the lock after the holder exited: $($_.Exception.Message)" }
if ($third) { $third.ReleaseMutex(); $third.Dispose() }
$holder.WaitForExit()
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the lock refuses a parallel caller and admits a waiting one after release' -ForegroundColor Green
