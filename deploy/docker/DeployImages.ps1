#Requires -Version 5.1
<#
.SYNOPSIS
  T-1416 (owner 22 Oct 2026: "commit-tagged images for instant rollback"): the one place that knows the commit tags.
  Every image a production deploy builds is tagged marketmind/<service>:<sha8> as well as :prod, so a rollback to the
  last good commit only retags those images :prod and recreates the containers (no build, no pip, no npm). When any
  of them is missing, the caller builds as before. Dot-sourced by Run-Docker.ps1, scripts/mm.ps1 and Daily-Cleanup.ps1.

  The history of commits whose post-deploy smoke passed is local-data\deploy-smoke\good-history.txt (newest first, one
  sha8 per line; mm.ps1 writes it next to last-good.txt). Daily-Cleanup keeps the commit-tagged images of the newest
  -Count of them (default 3: the deployed one, the last good one and the one before) regardless of age.
#>

function Get-MmSha8([string]$Sha) { return ("$Sha".Trim()).Substring(0, [Math]::Min(8, ("$Sha".Trim()).Length)).ToLowerInvariant() }

function Test-MmShaImages {
    # $true when every service's marketmind/<service>:<sha8> image exists locally
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Sha8)
    foreach ($svc in $Services) {
        if (-not (& docker image ls -q "marketmind/${svc}:$Sha8" 2>$null)) { return $false }
    }
    return $true
}

function Restore-MmShaImages {
    # Rollback without a build: retag marketmind/<service>:<sha8> as :<Tag> for every service. Returns $false (and
    # changes nothing) when any commit-tagged image is missing, so the caller builds instead.
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Sha8, [string]$Tag = 'prod')
    if (-not (Test-MmShaImages -Services $Services -Sha8 $Sha8)) { return $false }
    foreach ($svc in $Services) {
        & docker tag "marketmind/${svc}:$Sha8" "marketmind/${svc}:$Tag"
        if ($LASTEXITCODE -ne 0) { throw "T-1416: docker tag marketmind/${svc}:$Sha8 -> :$Tag failed" }
    }
    return $true
}

function Save-MmShaTags {
    # After a build: tag each freshly built marketmind/<service>:<Tag> image as :<sha8> too
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Sha8, [string]$Tag = 'prod')
    foreach ($svc in $Services) {
        if (-not (& docker image ls -q "marketmind/${svc}:$Tag" 2>$null)) { continue }   # not built by this run (e.g. a profile left out)
        & docker tag "marketmind/${svc}:$Tag" "marketmind/${svc}:$Sha8"
        if ($LASTEXITCODE -ne 0) { throw "T-1416: docker tag marketmind/${svc}:$Tag -> :$Sha8 failed" }
    }
}

function Add-MmGoodSha {
    # A smoke-passed commit goes to the top of good-history.txt (deduplicated, newest 20 kept)
    param([Parameter(Mandatory)] [string]$SmokeDir, [Parameter(Mandatory)] [string]$Sha)
    $file = Join-Path $SmokeDir 'good-history.txt'
    $sha8 = Get-MmSha8 $Sha
    $old = @(if (Test-Path -LiteralPath $file) { Get-Content -LiteralPath $file | ForEach-Object { $_.Trim() } | Where-Object { $_ -and $_ -ne $sha8 } })
    New-Item -ItemType Directory -Force -Path $SmokeDir | Out-Null
    Set-Content -LiteralPath $file -Value (@($sha8) + $old | Select-Object -First 20) -Encoding ascii
}

function Get-MmKeepShas {
    # The sha8 tags the cleanup keeps: last-good.txt plus the newest -Count entries of good-history.txt
    param([Parameter(Mandatory)] [string]$SmokeDir, [int]$Count = 3)
    $keep = @()
    $lastGood = Join-Path $SmokeDir 'last-good.txt'
    if (Test-Path -LiteralPath $lastGood) { $line = (Get-Content -LiteralPath $lastGood -TotalCount 1); if ($line) { $keep += Get-MmSha8 $line } }
    $history = Join-Path $SmokeDir 'good-history.txt'
    if (Test-Path -LiteralPath $history) {
        $keep += @(Get-Content -LiteralPath $history | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^[0-9a-f]{7,40}$' } |
            Select-Object -First $Count | ForEach-Object { Get-MmSha8 $_ })
    }
    return @($keep | Select-Object -Unique)
}
