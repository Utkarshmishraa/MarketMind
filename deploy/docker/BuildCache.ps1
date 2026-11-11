#Requires -Version 5.1
<#
.SYNOPSIS
  T-1569: trim the Docker build cache to a cap and report the size MEASURED afterwards (dot-source; Daily-Cleanup.ps1).

  Root cause (live check 24 Oct on 387f5b60: 7.1 GB cache against the 4 GB cap, while the cleanup printed "trimmed to
  4 GB"): with the containerd image store, BuildKit's --max-used-space only counts PRIVATE cache records. Records whose
  layers an image also uses are "shared" and left out, so the private part (3.6 GB) was already under 4 GB and the prune
  removed nothing, while `docker system df` (the figure the cap is checked against) counts all 7.1 GB. The cleanup then
  printed the target instead of a measurement. Not a wrong builder: `default` and `desktop-linux` both use the one
  Docker Desktop daemon (driver "docker"), so they share one cache.
  Fix: measure with `docker system df`; prune with --max-used-space first (keeps the hottest cache); while still above
  the cap, prune unused cache older than 72 h, 24 h, then 6 h; measure again and report it. T-2315: never 'all unused'
  (the pip/npm download layers stay), and a cap always applies (Daily-Cleanup.ps1 -KeepCacheGB, default 10).
#>

function ConvertFrom-MmDockerSize([string]$text) {
    # docker's human sizes are decimal (go-units): 7.103GB, 512.3MB, 4.096kB, 0B
    if ("$text" -notmatch '^\s*([\d.]+)\s*([kMGT]?B)') { return $null }
    $mult = @{ 'B' = 1; 'kB' = 1e3; 'MB' = 1e6; 'GB' = 1e9; 'TB' = 1e12 }[$Matches[2]]
    return [double]$Matches[1] * $mult
}

function Get-MmBuildCacheBytes {
    foreach ($row in @(& docker system df --format '{{.Type}}|{{.Size}}' 2>$null)) {
        $type, $size = "$row" -split '\|', 2
        if ($type -eq 'Build Cache') { return (ConvertFrom-MmDockerSize $size) }
    }
    return $null
}

function Format-MmGB($bytes) { if ($null -eq $bytes) { return 'unknown' }; return ('{0:0.0} GB' -f ($bytes / 1e9)) }

function Invoke-MmBuildCacheTrim {
    param([int]$KeepGB = 10, [switch]$DryRun)
    $cap = [double]$KeepGB * 1e9
    $before = Get-MmBuildCacheBytes
    if ($DryRun) {
        return [pscustomobject]@{ Before = $before; After = $before; Steps = @(); Over = ($null -ne $before -and $before -gt $cap)
            Line = "docker build cache $(Format-MmGB $before) now (cap $KeepGB GB); would prune with --max-used-space ${KeepGB}gb, then by age while above the cap" }
    }
    $steps = New-Object System.Collections.Generic.List[string]
    $failed = $null
    # T-2315 (owner 29 Oct: cap 10 GB, no 'all unused' pass): the last pass used to wipe every unused record, the pip/npm
    # download layers included, so the next dependency change downloaded everything again; age passes only now
    $passes = @(@('--max-used-space', "${KeepGB}gb"), @('--filter', 'until=72h'), @('--filter', 'until=24h'), @('--filter', 'until=6h'))
    # T-2987 (6 Nov audit F13; cleanup.jsonl 10 Nov 13:15 and 14:53: 10.95 / 10.98 GB after a deploy's trim): a deploy's
    # own build is under 6 h old, so the age passes keep it, and --max-used-space counts only the private records, so
    # the private part fits the cap while the measured total does not. Then lower the private target 1 GB at a time
    # (least recently used first, never 'all unused'), down to half the cap, until the measured total fits.
    for ($gb = $KeepGB - 1; $gb -ge [math]::Ceiling($KeepGB / 2); $gb--) { $passes += , @('--max-used-space', "${gb}gb") }
    $now = $before
    foreach ($pass in $passes) {
        if ($steps.Count -gt 0 -and $null -ne $now -and $now -le $cap) { break }
        $out = & docker builder prune -f @pass 2>&1
        $steps.Add($pass -join ' ')
        if ($LASTEXITCODE -ne 0) { $failed = "$(@($out) | Select-Object -Last 1)"; break }
        $now = Get-MmBuildCacheBytes
    }
    $after = Get-MmBuildCacheBytes
    $over = $null -eq $after -or $after -gt $cap
    $line = "docker build cache $(Format-MmGB $before) -> $(Format-MmGB $after) measured (cap $KeepGB GB; prune: $($steps -join ', '))"
    if ($failed) { $line = "WARN: build cache prune failed: $failed; $line" }
    elseif ($over) { $line = "WARN: still above the cap (cache in use by a build or an image): $line" }
    return [pscustomobject]@{ Before = $before; After = $after; Steps = @($steps); Over = $over; Line = $line }
}
