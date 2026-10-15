#Requires -Version 5.1
<#
.SYNOPSIS
  T-814 (owner approval 15 Oct 2026; T-810 RPO 24 h): the nightly consistent snapshot of the Docker data root.
  Runs Run-Docker.ps1 -Action snapshot -NoBuild (snapshot inside the Docker VM with the running image, then the
  restore drill) and appends one result line to local-data\snapshots\nightly.jsonl. Copy-only: it never deletes or
  prunes a snapshot (owner, 15 Oct: D: keeps everything and is cleaned up by hand; the watchdog's disk guard warns).
  Never touches Kite, orders or secrets (secrets are left out of the snapshot).
#>
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$snapRoot = Join-Path $root 'local-data\snapshots'
New-Item -ItemType Directory -Path $snapRoot -Force | Out-Null
$log = Join-Path $snapRoot 'nightly.jsonl'
$started = Get-Date
$before = @(Get-ChildItem -LiteralPath $snapRoot -Directory -ErrorAction SilentlyContinue | ForEach-Object Name)
$exit = 1
$detail = ''
try {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -Command "& '$PSScriptRoot\Run-Docker.ps1' -Action snapshot -NoBuild" 2>&1 | ForEach-Object { "$_" }
    $exit = $LASTEXITCODE
    $detail = (@($out) | Where-Object { $_ -match 'error|fail|throw' } | Select-Object -Last 3) -join ' | '
} catch {
    $detail = $_.Exception.Message
}
# Success is judged from the files only: the new snapshot has COMPLETE (snapshot finished) and DRILL_OK (Run-Docker.ps1
# writes it only after the restore drill passed), and no restore-drill-<stamp> copy is left. The child's exit code is
# recorded but not trusted: Windows PowerShell 5.1 turns docker compose's stderr progress lines into error records and
# exits 1 although everything succeeded (15 Oct 22:00 run).
$new = @(Get-ChildItem -LiteralPath $snapRoot -Directory | Where-Object { $before -notcontains $_.Name -and $_.Name -notlike 'restore-drill-*' } | ForEach-Object Name)
$drillLeft = @(Get-ChildItem -LiteralPath $snapRoot -Directory -Filter 'restore-drill-*' | Where-Object { $before -notcontains $_.Name })
$complete = $new.Count -eq 1 -and (Test-Path -LiteralPath (Join-Path $snapRoot "$($new[0])\COMPLETE")) -and (Test-Path -LiteralPath (Join-Path $snapRoot "$($new[0])\DRILL_OK"))
$files = $null; $databases = $null
if ($complete) {
    $manifest = Get-Content -LiteralPath (Join-Path $snapRoot "$($new[0])\manifest.json") -Raw | ConvertFrom-Json
    $files = @($manifest.files).Count; $databases = $manifest.databases
}
$entry = [ordered]@{
    at = $started.ToUniversalTime().ToString('o'); seconds = [int]((Get-Date) - $started).TotalSeconds
    ok = $complete -and ($drillLeft.Count -eq 0); snapshot = ($new -join ','); exit = $exit
    files = $files; databases = $databases; detail = $detail
}
Add-Content -LiteralPath $log -Value ($entry | ConvertTo-Json -Compress) -Encoding utf8
if (-not $entry.ok) { exit 1 }
