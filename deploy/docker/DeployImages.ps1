#Requires -Version 5.1
<#
.SYNOPSIS
  T-1416 (owner 22 Oct 2026: "commit-tagged images for instant rollback"): the one place that knows the commit tags.
  Every image a production deploy builds is tagged marketmind/<service>:<sha8> as well as :prod, so a rollback to the
  last good commit only retags those images :prod and recreates the containers (no build, no pip, no npm). When any
  of them is missing, the caller builds as before. Dot-sourced by Run-Docker.ps1, scripts/mm.ps1 and Daily-Cleanup.ps1.

  The history of commits whose post-deploy smoke passed is local-data\deploy-smoke\good-history.txt (newest first, one
  sha8 per line; scripts/post-deploy-smoke.sh writes it on every passed live smoke). Daily-Cleanup keeps the commit-tagged images of the newest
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

function Get-MmImageContentId {
    # T-1550 (23 Oct: four deploys of 7aa6bd1a rolled back for "ai does not run marketmind/ai:7aa6bd1a"): Docker's
    # containerd image store wraps every build in an OCI index whose digest (the image "Id", and a container's .Image)
    # changes on each build because of the build attestation, even when the image itself is byte-identical. Compose
    # decides "recreate or keep" on the platform manifest (its com.docker.compose.image label), so an unchanged ai was
    # rightly kept while the old Id comparison called it a failed deploy. This returns that platform manifest id
    # (the plain Id on the classic store, where there is no index).
    param([Parameter(Mandatory)] [string]$Ref)
    $platform = "$(& docker version -f '{{.Server.Os}}/{{.Server.Arch}}' 2>$null)".Trim()
    if ($platform) {
        $id = "$(& docker image inspect --platform $platform -f '{{.Id}}' $Ref 2>$null)".Trim()
        if ($LASTEXITCODE -eq 0 -and $id) { return $id }
    }
    return "$(& docker image inspect -f '{{.Id}}' $Ref 2>$null)".Trim()
}

function Test-MmAiRunning {
    # T-1172: is an AI service of this compose project running now (the on-demand rule: running -> redeployed)
    param([Parameter(Mandatory)] [string]$Project, [string[]]$AiServices = @('ai'))
    foreach ($ai in $AiServices) {
        if (& docker ps -q --filter "label=com.docker.compose.project=$Project" --filter "label=com.docker.compose.service=$ai") { return $true }
    }
    return $false
}

function Get-MmDeployServices {
    # T-1550: the ONE rule for which services an 'up' covers, read by Run-Docker.ps1 (the compose profile it passes)
    # and scripts/mm.ps1 (which running images it checks). Named services: exactly those. A full deploy: every service,
    # the AI services only on an ai-mode always host (T-1258) or when AI was running before the deploy (T-1172).
    param([Parameter(Mandatory)] [string[]]$AllServices, [string[]]$Service = @(), [bool]$AiAlways = $false,
        [bool]$AiRunning = $false, [string[]]$AiServices = @('ai'))
    $named = @($Service | Where-Object { $_ })
    if ($named.Count -gt 0) { return $named }
    if ($AiAlways -or $AiRunning) { return @($AllServices) }
    return @($AllServices | Where-Object { $_ -notin $AiServices })
}

function Get-MmShaMismatch {
    # T-1422 / T-1550: every service the deploy covers must run, and run the image content this SHA built
    # (marketmind/<service>:<sha8>, T-1416). Returns one line per problem; empty = deployed.
    param([Parameter(Mandatory)] [string]$Sha8, [Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Prefix)
    $bad = @()
    foreach ($svc in $Services) {
        $n = "$Prefix-$svc"
        $running = "$(& docker inspect -f '{{if .State.Running}}{{.Image}}{{end}}' $n 2>$null)".Trim()
        if (-not $running) { $bad += "$n is not running (the deploy covers $svc)"; continue }
        $built = Get-MmImageContentId "marketmind/${svc}:$Sha8"
        if (-not $built) { $bad += "$n`: image marketmind/${svc}:$Sha8 is missing"; continue }
        $have = Get-MmImageContentId $running
        if (-not $have) { $have = "$(& docker inspect -f '{{index .Config.Labels "com.docker.compose.image"}}' $n 2>$null)".Trim() }
        if ($have -ne $built) { $bad += "$n does not run marketmind/${svc}:$Sha8" }
    }
    return $bad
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
