#Requires -Version 5.1
<#
  T-382: ONE shared Windows-side data folder for every Windows account on the PC.
  Dot-source it:  . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1')

  Two Windows accounts share one PC (6 Oct 2026): the account that installed WSL runs the stack (WSL distributions are
  per-user and cannot be shared), but session exports, crash reports, launch logs and study reports used to land in that
  account's Desktop / %LOCALAPPDATA%, invisible to the other account. They now go to %ProgramData%\MarketMind\<Kind>\
  (readable and writable by every member of BUILTIN\Users once an elevated run has granted it; see Initialize-MmSharedDir).

  Fallback: when the shared folder cannot be created or written, the old per-user path is used with a one-line warning,
  so no tool ever stops because of the folder.
  Test overrides: $env:MARKETMIND_SHARED_ROOT (replaces %ProgramData%\MarketMind), $env:MARKETMIND_SHARED_FALLBACK
  (replaces the per-user fallback base). Nothing here touches WSL, services, Kite or .env.
#>

# Kind -> (sub folder under the shared root, legacy per-user folder that both accounts may still hold files in)
function Get-MmSharedKinds {
  $desk = ''; try { $desk = [Environment]::GetFolderPath('Desktop') } catch { }
  $local = "$env:LOCALAPPDATA"
  if ($env:MARKETMIND_SHARED_FALLBACK) { $desk = Join-Path $env:MARKETMIND_SHARED_FALLBACK 'Desktop'; $local = Join-Path $env:MARKETMIND_SHARED_FALLBACK 'Local' }
  return @{
    Sessions     = @{ Sub = 'Sessions';     Legacy = (Join-Path $desk 'MarketMind-Sessions') }
    CrashReports = @{ Sub = 'CrashReports'; Legacy = (Join-Path $local 'MarketMind') }
    Logs         = @{ Sub = 'Logs';         Legacy = (Join-Path $local 'MarketMind') }
    Reports      = @{ Sub = 'Reports';      Legacy = (Join-Path $local 'MarketMind\reports') }
    Diagnostics  = @{ Sub = 'Diagnostics';  Legacy = (Join-Path $local 'MarketMind\diagnostics') }
  }
}

function Get-MmSharedRoot {
  if ($env:MARKETMIND_SHARED_ROOT) { return $env:MARKETMIND_SHARED_ROOT }
  $pd = $env:ProgramData; if (-not $pd) { $pd = 'C:\ProgramData' }
  return (Join-Path $pd 'MarketMind')
}

# $true when this process runs elevated (administrator).
function Test-MmElevated {
  try { return ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) } catch { return $false }
}

# Can this account create a file in $Path? (ACL inspection lies on inherited rights; just try.)
function Test-MmWritable([string]$Path) {
  try {
    $probe = Join-Path $Path ('.write-probe-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    [IO.File]::WriteAllText($probe, 'x'); Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
    return $true
  } catch { return $false }
}

# Creates <root> and <root>\<Sub> and, ONLY when elevated, grants BUILTIN\Users Modify (OI)(CI) once on the root so the
# second Windows account can write too. Never throws; returns $true when the root exists afterwards.
# Run elevated by: Repair MarketMind (-> Install-DesktopLauncher.ps1) and Set-PhoneAccess.ps1.
function Initialize-MmSharedDir([string]$Sub = '') {
  $root = Get-MmSharedRoot
  try {
    if (-not (Test-Path -LiteralPath $root)) { New-Item -ItemType Directory -Force -Path $root -ErrorAction Stop | Out-Null }
    if ($Sub) { $p = Join-Path $root $Sub; if (-not (Test-Path -LiteralPath $p)) { New-Item -ItemType Directory -Force -Path $p -ErrorAction Stop | Out-Null } }
  } catch { return $false }
  if ((Test-MmElevated) -and -not $env:MARKETMIND_SHARED_ROOT) {
    try {
      $acl = (& icacls.exe $root 2>&1) -join ' '
      if ($acl -notmatch 'BUILTIN\\Users:\(OI\)\(CI\)\(M\)|BUILTIN\\Users:\(OI\)\(CI\)\(F\)') {
        & icacls.exe $root /grant '*S-1-5-32-545:(OI)(CI)M' /T /Q 2>&1 | Out-Null    # S-1-5-32-545 = BUILTIN\Users, language independent
      }
    } catch { }
  }
  return (Test-Path -LiteralPath $root)
}

# The folder for one kind of artifact. Shared when it can be created and written; else the legacy per-user path
# (created) plus a yellow warning. Also performs the one-time copy migration of legacy files (never moves or deletes).
function Get-MmSharedDir([string]$Kind, [switch]$NoMigrate, [switch]$Quiet) {
  $kinds = Get-MmSharedKinds
  if (-not $kinds.ContainsKey($Kind)) { throw "Get-MmSharedDir: unknown kind '$Kind'" }
  $k = $kinds[$Kind]
  $shared = Join-Path (Get-MmSharedRoot) $k.Sub
  $ok = (Initialize-MmSharedDir $k.Sub) -and (Test-MmWritable $shared)
  if ($ok) {
    if (-not $NoMigrate -and $Kind -ne 'Logs') { try { Copy-MmLegacyFiles -Kind $Kind -Quiet:$Quiet | Out-Null } catch { } }
    return $shared
  }
  if (-not $Quiet) { Write-Host "  [WARN] shared folder $shared is not writable by this account (run Repair MarketMind once as administrator); using $($k.Legacy)" -ForegroundColor Yellow }
  try { if (-not (Test-Path -LiteralPath $k.Legacy)) { New-Item -ItemType Directory -Force -Path $k.Legacy | Out-Null } } catch { }
  return $k.Legacy
}

# File name patterns that belong to a kind (legacy folders such as %LOCALAPPDATA%\MarketMind hold other state too).
function Get-MmSharedPattern([string]$Kind) {
  switch ($Kind) {
    'Sessions'     { return @('mia-*.tgz', 'mia-*.tgz.superseded-*') }
    'CrashReports' { return @('crash-report-*.txt') }
    'Logs'         { return @('launch.log') }
    'Reports'      { return @('*') }
    'Diagnostics'  { return @('*') }
  }
  return @('*')
}

# One-time migration: COPY (never move, never delete) the legacy files of a kind into the shared folder, skip files that
# already exist there with the same size, and leave README-moved-to-shared.txt in the legacy folder. Idempotent.
# Returns the list of copied file names.
function Copy-MmLegacyFiles([string]$Kind, [switch]$Quiet) {
  $k = (Get-MmSharedKinds)[$Kind]
  $shared = Join-Path (Get-MmSharedRoot) $k.Sub
  $copied = @()
  if (-not (Test-Path -LiteralPath $k.Legacy) -or -not (Test-Path -LiteralPath $shared)) { return $copied }
  if ((Resolve-Path -LiteralPath $k.Legacy).Path -eq (Resolve-Path -LiteralPath $shared).Path) { return $copied }
  foreach ($pat in (Get-MmSharedPattern $Kind)) {
    foreach ($f in @(Get-ChildItem -LiteralPath $k.Legacy -Filter $pat -File -ErrorAction SilentlyContinue)) {
      if ($f.Name -like 'README-moved-to-shared*') { continue }
      $dest = Join-Path $shared $f.Name
      if ((Test-Path -LiteralPath $dest) -and ((Get-Item -LiteralPath $dest).Length -eq $f.Length)) { continue }
      try { Copy-Item -LiteralPath $f.FullName -Destination $dest -Force -ErrorAction Stop; $copied += $f.Name } catch { }
    }
  }
  if ($copied.Count) {
    $readme = Join-Path $k.Legacy 'README-moved-to-shared.txt'
    $note = "MarketMind now keeps these files in $shared (shared by every Windows account on this PC).`r`n" +
            "The files here were COPIED there on $(Get-Date -Format 'yyyy-MM-dd HH:mm'); nothing was deleted. You may delete this folder's copies yourself.`r`n"
    try { Set-Content -Path $readme -Value $note -Encoding UTF8 } catch { }
    if (-not $Quiet) { Write-Host "  [INFO] copied $($copied.Count) file(s) from $($k.Legacy) to $shared (originals kept)" -ForegroundColor Gray }
  }
  return $copied
}

# Session export file name: never collides (minute stamp) -> mia-<host>-<date>-<HHMM>.tgz; the companion
# "latest" name for the day is mia-<host>-<date>-latest.tgz.
function Get-MmSessionExportName([string]$ComputerName, [string]$Date, [datetime]$Now) {
  $h = ($ComputerName -replace '[^A-Za-z0-9._-]', '-').ToLower()
  return @{ File = "mia-$h-$Date-$($Now.ToString('HHmm')).tgz"; Latest = "mia-$h-$Date-latest.tgz" }
}

# Keep a "latest" copy of the export: a hard link when the volume allows it (no extra space), else a copy.
function Set-MmLatestCopy([string]$File, [string]$Latest) {
  try { if (Test-Path -LiteralPath $Latest) { Remove-Item -LiteralPath $Latest -Force -ErrorAction Stop } } catch { }
  try { New-Item -ItemType HardLink -Path $Latest -Target $File -ErrorAction Stop | Out-Null; return 'link' }
  catch { try { Copy-Item -LiteralPath $File -Destination $Latest -Force -ErrorAction Stop; return 'copy' } catch { return '' } }
}

# -- Owner of the install (user, 7 Oct 2026) -----------------------------------------------------------------------
# WSL distributions are per Windows account, so ONE account owns and runs the stack (services, Kite login, data) and
# every other account on the PC is a guest that opens the owner's dashboards. <shared root>\owner.json names the owner
# (SID + name); it is written by the installer on first install and by Move-MarketMindOwner.ps1 on a hand-over.
# No owner.json = legacy machine: every account behaves as before.
function Get-MmOwnerFile { Join-Path (Get-MmSharedRoot) 'owner.json' }
function Get-MmMe {
  $id = [Security.Principal.WindowsIdentity]::GetCurrent()
  [pscustomobject]@{ Name = $id.Name; Sid = $id.User.Value }
}
function Get-MmOwner {
  $f = Get-MmOwnerFile
  if (-not (Test-Path -LiteralPath $f)) { return $null }
  try { $o = Get-Content -LiteralPath $f -Raw | ConvertFrom-Json; if ($o.Sid) { return $o } } catch { }
  return $null
}
function Set-MmOwner([string]$Name, [string]$Sid, [string]$Note = '') {
  [void](Initialize-MmSharedDir)
  $o = [ordered]@{ Name = $Name; Sid = $Sid; Since = (Get-Date).ToString('yyyy-MM-ddTHH:mm:ss'); Note = $Note }
  Set-Content -LiteralPath (Get-MmOwnerFile) -Value ($o | ConvertTo-Json) -Encoding ASCII
}
# $true when another account owns the install (this account must not start, update or repair a copy of its own).
function Test-MmGuest {
  $o = Get-MmOwner
  return [bool]($o -and $o.Sid -ne (Get-MmMe).Sid)
}
# Guest launch: open the owner's dashboards when they answer, else say what to do. Returns $true when they answer.
function Invoke-MmGuestOpen([switch]$NoBrowser) {
  $o = Get-MmOwner
  Write-Host "  MarketMind on this PC is owned and run by the Windows account '$($o.Name)'." -ForegroundColor Cyan
  Write-Host '  This account uses that copy (one copy per PC: one Kite login, one set of data).' -ForegroundColor Gray
  $up = $false
  try { $null = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:3000/dashboard' -TimeoutSec 8; $up = $true } catch { }
  if ($up) {
    # User 9 Oct 2026: only the MIA dashboard opens; AIAD (:3100) is linked from it.
    if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:3000/dashboard' }
    Write-Host '  [OK] opened the MIA dashboard (AIAD :3100 is linked from it).' -ForegroundColor Green
  } else {
    Write-Host "  [!] It is not answering: '$($o.Name)' must be signed in with MarketMind started." -ForegroundColor Yellow
    Write-Host "      Switch user to '$($o.Name)' (do not sign out), click MarketMind there, then switch back and click it again." -ForegroundColor Yellow
  }
  return $up
}

# Newest session file of a day in a folder (timestamped names first, then the old single-name form), excluding "latest".
function Get-MmNewestSession([string]$Folder, [string]$Date) {
  @(Get-ChildItem -LiteralPath $Folder -Filter "mia-*-$Date*.tgz" -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -notlike '*-latest.tgz' } | Sort-Object LastWriteTime -Descending)
}

# T-476 (PMO L7): the session file the evening study may use. On a trading day (weekday) once $CutOff IST (15:50, when
# the session archives are written) has passed, an export written BEFORE the cut-off (e.g. a 02:03 pre-session export)
# is stale: it is listed in .Stale (the caller renames it *.superseded-<stamp>) and .File stays empty so a new export is
# made. Before the cut-off, and on weekends, the newest export is used as before. Times are compared in IST.
function Get-MmFreshSession([string]$Folder, [string]$Date, [datetime]$NowIst, [string]$CutOff = '15:50') {
  $all = @(Get-MmNewestSession $Folder $Date)
  $day = [datetime]::ParseExact($Date, 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
  $cut = $day.Add([TimeSpan]$CutOff)
  $fresh = $all; $stale = @()
  if ($day.DayOfWeek -notin 'Saturday', 'Sunday' -and $NowIst -ge $cut) {
    $istOf = { param($f) [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId($f.LastWriteTimeUtc, 'India Standard Time') }
    $fresh = @($all | Where-Object { (& $istOf $_) -ge $cut })
    $stale = @($all | Where-Object { (& $istOf $_) -lt $cut })
  }
  [pscustomobject]@{ File = $(if ($fresh.Count -gt 0) { $fresh[0] } else { $null }); Stale = $stale; CutOff = $cut }
}
