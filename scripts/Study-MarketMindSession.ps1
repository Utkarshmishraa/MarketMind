#Requires -Version 5.1
<#
.SYNOPSIS
  One click after the market closes (T-230): export today's MarketMind session if it is not exported yet, import it
  into a study folder inside WSL (never the live databases), build the aggregate report and put REPORT.md +
  summary.json into this checkout at evidence\sessions\<date>-<host>\ for Claude to review and commit.
  Runs `marketmind session export|import|report` inside WSL as root for you.
  The session .tgz holds your account and trade data and stays on this machine; only the aggregate report (counts,
  no quantities, prices, P&L, account ids or tokens) is written into the checkout.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [string]$File = '', [switch]$NoLive, [switch]$Yes, [switch]$Publish)
# -Publish (used by the evening scheduled task (19:45 IST, after the nightly session bundle, T-251) and its 08:00 next-morning rerun, see Install-StudySchedule.ps1): commit ONLY the report folder and push
# it to develop through the normal pre-push release gate, so the developers get the study without anyone clicking.
$ErrorActionPreference = 'Continue'
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }
function Fail($msg) { Write-Host "  $msg" -ForegroundColor Red; Write-Host '  Send this window''s text to the developers.' -ForegroundColor Red; Done 1 }
function To-Wsl($path) { (& wsl.exe -d $Distro wslpath -a ($path -replace '\\', '/')).Trim() }   # wsl.exe drops backslashes

# Study folder name (<host>-<date>) = the archive's single top folder: read the first real tar header (PAX
# extended headers, typeflag x/g, are skipped together with their data), no extraction.
function Get-StudyName($path) {
  $fs = [IO.File]::OpenRead($path)
  try {
    $gz = New-Object IO.Compression.GZipStream($fs, [IO.Compression.CompressionMode]::Decompress)
    function Read-Block { $b = New-Object byte[] 512; $n = 0
      while ($n -lt 512) { $r = $gz.Read($b, $n, 512 - $n); if ($r -le 0) { return $null }; $n += $r }; return ,$b }
    for ($i = 0; $i -lt 16; $i++) {
      $h = Read-Block; if ($null -eq $h) { return '' }
      $type = [char]$h[156]
      if ($type -eq 'x' -or $type -eq 'g') {
        $size = [Convert]::ToInt64(([Text.Encoding]::ASCII.GetString($h, 124, 12)).Trim([char]0, ' '), 8)
        for ($k = 0; $k -lt [math]::Ceiling($size / 512); $k++) { [void](Read-Block) }
        continue
      }
      return ([Text.Encoding]::UTF8.GetString($h, 0, 100)).Split([char]0)[0].Split('/')[0]
    }
    return ''
  } finally { $fs.Dispose() }
}

$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ist = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, 'India Standard Time')
$today = $ist.ToString('yyyy-MM-dd')
# T-251: before noon IST this is the MORNING RERUN of the previous trading day's study (see below); otherwise today's.
$rerun = $Publish -and $ist.TimeOfDay -lt [TimeSpan]'12:00'
if ($rerun) {
  $prev = $ist.Date.AddDays(-1); while ($prev.DayOfWeek -in 'Saturday', 'Sunday') { $prev = $prev.AddDays(-1) }
  $today = $prev.ToString('yyyy-MM-dd')
}
. (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1')      # T-382: exports and report copies in the shared folder (both Windows accounts)
$folder = Get-MmSharedDir 'Sessions'
Write-Host "`n  MarketMind session study`n" -ForegroundColor White
if ($Publish) {
  if ($ist.DayOfWeek -in 'Saturday', 'Sunday') { Write-Host '  Weekend: no session to study.'; Done 0 }
  $branch = (& git -C $root rev-parse --abbrev-ref HEAD).Trim()
  if ($branch -ne 'develop') { Fail "Publishing needs the develop branch (this checkout is on '$branch')." }
  & git -C $root pull --ff-only --quiet origin develop
  if ($LASTEXITCODE -ne 0) { Fail 'git pull failed (local changes?). Nothing was published.' }
}

# 0. T-251: make sure the nightly bundle exists (a no-op when it is complete; --wait-minutes 0 = do not wait for batches).
#    The published report is built AFTER the bundle so the scoreboard labels exist; if they are still missing the
#    report says so and the 08:00 rerun replaces it.
if ($Publish) {
  & wsl.exe -d $Distro -u root -- marketmind session bundle --date $today --wait-minutes 0 | ForEach-Object { Write-Host "  $_" }
}
if ($rerun) {
  $summary = Get-ChildItem -Path (Join-Path $root 'evidence\sessions') -Directory -Filter "$today-*" -ErrorAction SilentlyContinue |
             ForEach-Object { Join-Path $_.FullName 'summary.json' } | Where-Object { Test-Path $_ } | Select-Object -First 1
  if ($summary -and (Get-Content $summary -Raw) -notmatch '"labels_missing":\s*true') {
    Write-Host "  The report for $today already has its outcome labels: nothing to redo."; Done 0
  }
  # Replace the evening export so the rerun sees the finished data.
  Get-ChildItem -Path $folder -Filter "mia-*-$today*.tgz" -File -ErrorAction SilentlyContinue |
    ForEach-Object { Rename-Item $_.FullName ($_.Name + '.superseded-' + (Get-Date -Format 'yyyyMMddHHmm')) }
}

# 1. The session file: today's newest export (timestamped names, T-382), or export today's session now.
#    T-476: on a trading day after 15:50 IST an export written before 15:50 (a pre-session export) is superseded and a
#    fresh one is made (Get-MmFreshSession, one cut-off). -File always wins.
if (-not $File) {
  $pick = Get-MmFreshSession $folder $today $ist '15:50'
  foreach ($old in $pick.Stale) {
    Write-Host "  $($old.Name) was written before $($pick.CutOff.ToString('yyyy-MM-dd HH:mm')) IST: superseded, exporting a fresh one." -ForegroundColor Yellow
    Rename-Item -LiteralPath $old.FullName ($old.Name + '.superseded-' + (Get-Date -Format 'yyyyMMddHHmm'))
  }
  $found = @(if ($pick.File) { $pick.File })
  if ($found.Count -eq 0) {
    Write-Host "  No session file for $today yet: exporting today's session first." -ForegroundColor Cyan
    if ($ist.DayOfWeek -notin 'Saturday', 'Sunday' -and $ist.TimeOfDay -lt [TimeSpan]'15:50') {
      Write-Host '  The session is not over yet (archives are written after 15:50 IST). Export and study anyway? (y/N)' -ForegroundColor Yellow
      if (-not $Yes -and (Read-Host) -notmatch '^[yY]') { Done 1 }
    }
    & (Join-Path $PSScriptRoot 'Export-MarketMindSession.ps1') -Distro $Distro -Date $today -Yes
    $found = @(Get-MmNewestSession $folder $today)
    if ($found.Count -eq 0) { Fail 'The export did not produce a session file (see above).' }
  }
  $File = $found[0].FullName
}
if (-not (Test-Path $File)) { Fail "$File not found." }
Write-Host "  Session file: $File" -ForegroundColor Gray
$name = Get-StudyName $File
if ($name -notmatch '^(?<host>[A-Za-z0-9._-]{1,64})-(?<date>\d{4}-\d{2}-\d{2})$') {
  Fail "$File is not a MarketMind session export (top folder '$name')."
}
$sessionDate, $sessionHost = $Matches['date'], $Matches['host'].ToLower()

# 2. Import into /var/lib/mia/study/<host>-<date>/ unless that study already exists (import refuses duplicates).
$list = (& wsl.exe -d $Distro -u root -- marketmind session list) -join "`n"
if ($list -match "(?m)^$([regex]::Escape($name))\s") {
  Write-Host "  Already imported: $name" -ForegroundColor Gray
} else {
  & wsl.exe -d $Distro -u root -- marketmind session import (To-Wsl $File)
  if ($LASTEXITCODE -ne 0) { Fail "Import failed (exit $LASTEXITCODE)." }
}

# 3. Report straight into this checkout (counts only; the study copy is read-only).
$dest = Join-Path $root "evidence\sessions\$sessionDate-$sessionHost"
New-Item -ItemType Directory -Force -Path $dest | Out-Null
Write-Host "`n  Building the report (includes marketmind verify on this machine; can take a few minutes) ..." -ForegroundColor Cyan
$reportArgs = @('session', 'report', $name, '--out', (To-Wsl $dest))
if ($NoLive) { $reportArgs += '--no-live' }
$output = & wsl.exe -d $Distro -u root -e marketmind @reportArgs
$code = $LASTEXITCODE
$output | ForEach-Object { Write-Host "  $_" }
if ($code -ne 0 -or -not (Test-Path (Join-Path $dest 'REPORT.md'))) { Fail "Report failed (exit $code)." }

$rel = "evidence/sessions/$sessionDate-$sessionHost"
Write-Host "`n  [OK] $dest\REPORT.md and summary.json" -ForegroundColor Green
# T-382: a copy of the report where BOTH Windows accounts can read it (the checkout copy above is what gets committed).
try {
  $shareRep = Join-Path (Get-MmSharedDir 'Reports' -Quiet) "sessions\$sessionDate-$sessionHost"
  New-Item -ItemType Directory -Force -Path $shareRep | Out-Null
  Copy-Item -Path (Join-Path $dest '*') -Destination $shareRep -Force -ErrorAction Stop
  Write-Host "       shared copy: $shareRep" -ForegroundColor Gray
} catch { Write-Host "  [WARN] could not copy the report to the shared folder: $($_.Exception.Message)" -ForegroundColor Yellow }
if ($Publish) {
  # Only the report folder is committed (aggregates; personal trades as counts). Push goes through the release gate.
  & git -C $root config core.hooksPath .githooks
  & git -C $root add -- $rel
  & git -C $root commit --quiet -m "Session study $sessionDate ($sessionHost): aggregate report (automatic, T-230)" -- $rel
  if ($LASTEXITCODE -ne 0) { Write-Host '  Nothing new to commit (report unchanged).' -ForegroundColor Gray; Done 0 }
  for ($try = 1; $try -le 2; $try++) {
    & git -C $root push --quiet origin develop
    if ($LASTEXITCODE -eq 0) { Write-Host "  [OK] Published $rel to GitHub (develop)." -ForegroundColor Green; Done 0 }
    & git -C $root pull --rebase --quiet origin develop
  }
  Fail 'Push failed (release gate or network). The report is committed locally; run this again later.'
}
Write-Host '  Next step:' -ForegroundColor Cyan
Write-Host "  Ask Claude to review $rel/REPORT.md, commit only that folder and push." -ForegroundColor Cyan
Write-Host '  (The session .tgz stays on this machine: never commit or share it.)' -ForegroundColor Gray
Done 0
