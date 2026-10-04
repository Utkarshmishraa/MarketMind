<#
.SYNOPSIS
  Stop the AIAD backend and web UI that scripts\start-aiad.ps1 started.
  Only the processes recorded in .aiad-run\pids.json (and their children) are stopped.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root ".aiad-run\pids.json"
if (-not (Test-Path $pidFile)) { Write-Host "Nothing recorded to stop."; exit 0 }
$info = Get-Content $pidFile -Raw | ConvertFrom-Json
foreach ($name in "api", "ui") {
    $id = $info.$name
    if ($id) {
        # taskkill /T also stops child processes (npm starts node as a child).
        if (Get-Process -Id $id -ErrorAction SilentlyContinue) {
            & taskkill.exe /PID $id /T /F | Out-Null
            Write-Host "Stopped $name (pid $id)."
        } else {
            Write-Host "$name (pid $id) was already stopped."
        }
    }
}
Remove-Item $pidFile -Force
