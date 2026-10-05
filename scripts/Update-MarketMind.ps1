#Requires -Version 5.1
<#
.SYNOPSIS
  Update MarketMind to the latest code of this checkout's branch and deploy it inside WSL.
  1. git pull (fast-forward only; refuses if you have local changes)
  2. wsl -u root -- marketmind update <branch>   (MIA + AIAD rebuilt, services restarted, rolls back if unhealthy)
  3. marketmind health
  Safe to run any time outside market hours; during market hours it asks first.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$Yes)
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
function Step($m) { Write-Host "`n> $m" -ForegroundColor Cyan }
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }

Write-Host "`n  MarketMind update`n" -ForegroundColor White
$branch = (& git -C $root rev-parse --abbrev-ref HEAD).Trim()
if ($branch -eq 'HEAD' -or -not $branch) { Write-Host '  Detached checkout: git checkout main, then run this again.' -ForegroundColor Red; Done 1 }

$ist = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, 'India Standard Time')
$marketHours = $ist.DayOfWeek -notin 'Saturday', 'Sunday' -and $ist.TimeOfDay -ge [TimeSpan]'09:00' -and $ist.TimeOfDay -le [TimeSpan]'15:35'
if ($marketHours -and -not $Yes) {
  Write-Host '  Market hours: updating restarts the servers for 1-3 minutes.' -ForegroundColor Yellow
  if ((Read-Host '  Update now anyway? (y/N)') -notmatch '^[yY]') { Done 0 }
}

$lock = Join-Path $root '.git\index.lock'
if (Test-Path $lock) {
  # A crashed git (or an interrupted update) leaves this behind and blocks every git command.
  if (Get-Process git -ErrorAction SilentlyContinue) { Write-Host '  Git is busy (close VS Code / other Git windows) and run Update again.' -ForegroundColor Red; Done 1 }
  Remove-Item $lock -Force; Write-Host '  Removed a stale .git\index.lock (no Git was running).' -ForegroundColor Yellow
}

Step "git pull ($branch)"
& git -C $root fetch --quiet origin
$behind = [int](& git -C $root rev-list --count "HEAD..origin/$branch")
if ($behind -eq 0) { Write-Host '  Already up to date with GitHub.' }
else {
  cmd /c "git -C `"$root`" pull --ff-only --quiet origin $branch >nul 2>&1"
  if ($LASTEXITCODE -ne 0) {
    # Machines that only run MarketMind never edit code here, so align with GitHub — but keep everything first:
    # local edits go to a stash and the old commit to a backup branch (nothing is deleted).
    $stamp = Get-Date -Format 'yyyyMMdd-HHmm'
    Write-Host "  git pull failed (local changes or a diverged branch). Backing up and aligning with GitHub..." -ForegroundColor Yellow
    cmd /c "git -C `"$root`" stash push -u -m update-backup-$stamp >nul 2>&1"
    cmd /c "git -C `"$root`" branch update-backup-$stamp >nul 2>&1"
    cmd /c "git -C `"$root`" reset --hard --quiet origin/$branch >nul 2>&1"
    if ($LASTEXITCODE -ne 0) { Write-Host '  Could not align with GitHub. Nothing was deployed. See docs/OPERATIONS.md section 4.' -ForegroundColor Red; Done 1 }
    Write-Host "  Aligned with GitHub. Your previous state is kept as branch update-backup-$stamp (and 'git stash list')." -ForegroundColor Green
  }
  Write-Host "  Pulled $behind commit(s): now $((& git -C $root rev-parse --short HEAD).Trim())" -ForegroundColor Green
  # PowerShell already loaded this file before the pull: if the pull changed it, run the new version instead so a
  # single click always uses the latest update logic (the pull inside it is then a no-op).
  if (-not $env:MARKETMIND_UPDATE_REEXEC -and ((& git -C $root diff --name-only "HEAD@{1}" HEAD) -contains 'scripts/Update-MarketMind.ps1')) {
    $env:MARKETMIND_UPDATE_REEXEC = '1'
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath @PSBoundParameters
    exit $LASTEXITCODE
  }
}

# T-202: generated files (aiad/build) and file-mode flips in /opt/marketmind must never block an update. This runs
# from the checkout just pulled, so even a machine whose deployed update logic is older gets the fix.
$wslRoot = (& wsl.exe -d $Distro wslpath -a ($root -replace '\\', '/')).Trim()   # wsl.exe drops backslashes
& wsl.exe -d $Distro -u root -- bash "$wslRoot/scripts/preclean-deployed.sh"

Step "Deploy inside WSL (marketmind update $branch)"
& wsl.exe -d $Distro -u root -- marketmind update $branch
$code = $LASTEXITCODE
if ($code -ne 0) {
  Write-Host "  Update did not complete (exit $code). Details: wsl -d $Distro -u root -- tail -60 /var/log/marketmind-install.log" -ForegroundColor Red
  Done $code
}

Step 'Health'
& wsl.exe -d $Distro -- marketmind health

# T-172: what the browser on this Windows machine actually reaches (WSL networking + CORS), not only WSL itself.
Step 'Browser path from Windows'
$bad = 0
$news = '/news?window_hours=72&region=ALL&large_only=false&include_us_macro=true&min_sources=1&offset=0&limit=18&refresh=false'
# T-223: connect via 127.0.0.1 only. Windows resolves `localhost` to ::1 first and the WSL services listen on
# 127.0.0.1 only (they must stay loopback-only), so each `localhost` request waited ~21 s for the IPv6 SYN to
# time out. Both page origins are still sent as the Origin header, so CORS for either origin stays checked.
foreach ($origin in 'http://localhost:3000', 'http://127.0.0.1:3000') {
  foreach ($api in @('http://127.0.0.1:8000')) {
    try {
      $r = Invoke-WebRequest -UseBasicParsing "$api$news" -Headers @{ Origin = $origin } -TimeoutSec 60
      $acao = $r.Headers['Access-Control-Allow-Origin']
      if ($r.StatusCode -eq 200 -and $acao -eq $origin) { Write-Host "  [PASS] news $api from page $origin" -ForegroundColor Green }
      else { Write-Host "  [FAIL] news $api from page $origin : HTTP $($r.StatusCode), CORS '$acao'" -ForegroundColor Red; $bad++ }
    } catch { Write-Host "  [FAIL] news $api from page $origin : $($_.Exception.Message)" -ForegroundColor Red; $bad++ }
  }
}
foreach ($page in 'http://127.0.0.1:3000/news', 'http://127.0.0.1:4173/', 'http://127.0.0.1:3100/') {
  try { $null = Invoke-WebRequest -UseBasicParsing $page -TimeoutSec 60; Write-Host "  [PASS] $page" -ForegroundColor Green }
  catch { Write-Host "  [FAIL] $page : $($_.Exception.Message)" -ForegroundColor Red; $bad++ }
}
# Desktop icons: new ones (e.g. Export/Import MarketMind Session) appear after an update, no Repair needed.
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\Install-DesktopLauncher.ps1') | Out-Null
# T-230: the evening study publishes itself (weekdays 16:15 IST), so nobody has to carry files between machines.
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\Install-StudySchedule.ps1') | Out-Null
if ($bad) { Write-Host "  $bad check(s) failed from Windows. Send this window's text (and 'wsl -u root -- marketmind verify') to the developers." -ForegroundColor Red; Done 1 }
Done 0
