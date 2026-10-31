<#
.SYNOPSIS
  Daily reference comparison: compare the day's Liquide reference alerts with MIA and record the result.
  Safe to run at any time and any number of times; a failure is recorded in the log and the exit code,
  never a crash. Does not start, stop or change MIA.

.DESCRIPTION
  Schedule it yourself (this script does not register itself), for example every day at 16:30:
    schtasks /Create /SC DAILY /ST 16:30 /TN "AIAD reference daily" /TR "powershell -NoProfile -File D:\Projects\AIAD\scripts\run-daily-reference.ps1"
  Output is appended to %LOCALAPPDATA%\AIAD\reference-daily.log
#>
param([string]$Session = "")
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$router = Join-Path $root ".venv\Scripts\ai-router.exe"
$dataDir = if ($env:AIAD_DATA_DIR) { $env:AIAD_DATA_DIR } else { Join-Path $env:LOCALAPPDATA "AIAD" }
New-Item -ItemType Directory -Force $dataDir | Out-Null
$log = Join-Path $dataDir "reference-daily.log"
$stamp = (Get-Date).ToString("s")

if (-not (Test-Path $router)) {
    Add-Content $log "[$stamp] ai-router not found at $router; run the project setup first."
    exit 3
}
$args2 = @("reference", "daily")
if ($Session) { $args2 += @("--session", $Session) }
$out = & $router @args2 2>&1 | Out-String
$code = $LASTEXITCODE
Add-Content $log "[$stamp] exit=$code`n$out"
if ($log -and (Get-Item $log).Length -gt 5MB) {
    Move-Item $log "$log.old" -Force   # one rotated copy; the database holds the real record
}
exit $code
