<#
.SYNOPSIS
    Check Athena data directory disk usage on Windows.

.DESCRIPTION
    Reads DATA_DIR and STORAGE_MAX_GB from .env and reports how much disk
    space the data directory is consuming.  Exits with code 1 and a warning
    message when usage exceeds 90 % of the configured limit.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\storage-check.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Continue"

$ROOT     = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ENV_FILE = Join-Path $ROOT ".env"

$DATA_DIR       = $null
[double]$LIMIT_GB = 200

if (Test-Path $ENV_FILE) {
    foreach ($line in (Get-Content $ENV_FILE -Encoding UTF8)) {
        $line = $line.Trim()
        if ($line -match "^DATA_DIR\s*=\s*(.+)$")       { $DATA_DIR  = $Matches[1].Trim() }
        if ($line -match "^STORAGE_MAX_GB\s*=\s*(\d+)") { $LIMIT_GB  = [double]$Matches[1] }
    }
}

if (-not $DATA_DIR) {
    $DATA_DIR = Join-Path $ROOT "data"
} elseif (-not [System.IO.Path]::IsPathRooted($DATA_DIR)) {
    $DATA_DIR = Join-Path $ROOT $DATA_DIR
}

if (-not (Test-Path $DATA_DIR)) {
    Write-Host "Data directory does not exist yet: $DATA_DIR"
    exit 0
}

$usedBytes = (Get-ChildItem $DATA_DIR -Recurse -ErrorAction SilentlyContinue |
              Measure-Object -Property Length -Sum).Sum
$usedBytes = if ($usedBytes) { $usedBytes } else { 0 }
$usedGB    = [math]::Round($usedBytes / 1GB, 2)

Write-Host ("Athena data usage: {0:F2} GB / {1} GB   ({2})" -f $usedGB, $LIMIT_GB, $DATA_DIR)

$warnThreshold = $LIMIT_GB * 0.9
if ($usedGB -gt $warnThreshold) {
    Write-Warning ("Storage usage {0:F2} GB exceeds 90 %% of the {1} GB limit." -f $usedGB, $LIMIT_GB)
    exit 1
}
