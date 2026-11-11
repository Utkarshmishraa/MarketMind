#Requires -Version 5.1
# T-1569: the build-cache trim with a stubbed docker (functions win over programs): nothing is pruned for real.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-BuildCache.ps1
$dockerDir = Split-Path $PSScriptRoot -Parent
. (Join-Path $dockerDir 'BuildCache.ps1')
$global:Calls = New-Object System.Collections.Generic.List[string]
$global:Sizes = @()      # Build Cache size docker system df reports, one per df call (the last repeats)
$global:Df = 0
$global:PruneFails = $false
function docker {
    $global:Calls.Add(($args -join ' '))
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'system' -and $args[1] -eq 'df') {
        $i = [math]::Min($global:Df, $global:Sizes.Count - 1); $global:Df++
        return @('Images|10.32GB', 'Containers|757.8kB', 'Local Volumes|12.03GB', "Build Cache|$($global:Sizes[$i])")
    }
    if ($args[0] -eq 'builder' -and $args[1] -eq 'prune') {
        if ($global:PruneFails) { $global:LASTEXITCODE = 1; return 'ERROR: unknown flag' }
        return 'Total: 0B'
    }
}
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }
function Reset([string[]]$sizes) { $global:Calls.Clear(); $global:Sizes = $sizes; $global:Df = 0; $global:PruneFails = $false }
function Prunes { @($global:Calls | Where-Object { $_ -like 'builder prune*' }) }

Check 'sizes parse as decimal units' ([math]::Round((ConvertFrom-MmDockerSize '7.103GB')) -eq 7103000000 -and [math]::Round((ConvertFrom-MmDockerSize '512.3MB')) -eq 512300000 -and (ConvertFrom-MmDockerSize '0B') -eq 0)

# 1. the 24 Oct live case: --max-used-space frees nothing (shared records not counted), the age passes do
Reset @('7.103GB', '7.103GB', '5.2GB', '3.9GB')
$r = Invoke-MmBuildCacheTrim -KeepGB 4
Check 'live case: max-used-space first, then age passes until under the cap' ((Prunes)[0] -like '*--max-used-space 4gb' -and (Prunes)[1] -like '*until=72h' -and (Prunes)[2] -like '*until=24h' -and (Prunes).Count -eq 3)
Check 'live case: reports the measured sizes, not the target' ($r.Line -like 'docker build cache 7.1 GB -> 3.9 GB measured (cap 4 GB*' -and $r.After -eq 3.9e9 -and -not $r.Over)
Check 'live case: never says "trimmed to 4 GB"' ($r.Line -notlike '*trimmed to*')

# 2. already under the cap after the first pass: only the max-used-space prune (hot cache stays)
Reset @('4.5GB', '3.2GB')
$r = Invoke-MmBuildCacheTrim -KeepGB 4
Check 'under the cap after pass 1: one prune only' ((Prunes).Count -eq 1 -and $r.Line -like '*4.5 GB -> 3.2 GB measured*' -and -not $r.Over)

# 3. still above the cap after every pass (cache held by images): all passes run and the line warns
Reset @('9GB')
$r = Invoke-MmBuildCacheTrim -KeepGB 4
Check 'stuck above the cap: age passes, then lower LRU targets down to half the cap, never all unused (T-2315, T-2987)' ((Prunes).Count -eq 6 -and (Prunes)[4] -like '*--max-used-space 3gb' -and (Prunes)[5] -like '*--max-used-space 2gb' -and -not ((Prunes) -contains 'builder prune -f'))
Check 'stuck above the cap: WARN with the measured size' ($r.Over -and $r.Line -like 'WARN: still above the cap*9.0 GB -> 9.0 GB measured*')

# 3b. T-2987: right after a deploy (10 Nov 13:15: 10.95 GB), the fresh build survives the age passes; one lower LRU
#     target brings the measured total under the cap and the passes stop there
Reset @('10.98GB', '10.98GB', '10.98GB', '10.98GB', '10.98GB', '9.6GB')
$r = Invoke-MmBuildCacheTrim -KeepGB 10
Check 'after a deploy: under the cap with one lower LRU target' ((Prunes).Count -eq 5 -and (Prunes)[4] -like '*--max-used-space 9gb' -and -not $r.Over -and $r.Line -like '*11.0 GB -> 9.6 GB measured*')

# 4. a prune that fails is reported, and the passes stop
Reset @('7GB'); $global:PruneFails = $true
$r = Invoke-MmBuildCacheTrim -KeepGB 4
Check 'a failed prune: WARN with docker''s message, no further passes' ($r.Line -like 'WARN: build cache prune failed: ERROR: unknown flag*' -and (Prunes).Count -eq 1)

# 5. dry run: measures, prunes nothing
Reset @('7.103GB')
$r = Invoke-MmBuildCacheTrim -KeepGB 4 -DryRun
Check 'dry run: no prune, reports the measured size' ((Prunes).Count -eq 0 -and $r.Line -like 'docker build cache 7.1 GB now (cap 4 GB)*')

if ($bad) { Write-Output "FAILED: $bad check(s)"; exit 1 }
Write-Output 'PASSED'
exit 0
