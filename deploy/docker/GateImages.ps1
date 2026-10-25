<#
  T-1921 (owner 25 Oct 2026: "build once, test the artifact, ship it"). With deploy\ops.conf GATE_BUILD_ONCE=1,
  scripts\mm.ps1 gate first builds the release images of the commit as marketmind/<service>:gate-<12 hex of its git
  tree> (Run-Docker.ps1 -Action build -ImageTag; :prod and the running stack are never touched), the release gate runs
  the client e2e against that built web image, and only after a passed gate are the images tagged :<sha8> (the tag the
  deploy reuses, T-1416 / T-1707) with their ids written to local-data\gate-logs\<sha8>\images.txt. The deploy then
  reuses an image only while its id still matches that record; a mismatch rebuilds as before. GATE_BUILD_ONCE=0 (or a
  missing record) leaves the gate and the deploy exactly as they were.
  Functions only; DeployImages.ps1 (Get-MmImageContentId) must be loaded first.
#>

function Test-MmGateBuildOnce {
    # $true when deploy\ops.conf GATE_BUILD_ONCE is on (1/true/yes/on); missing or anything else = off
    param([Parameter(Mandatory)] [hashtable]$Conf)
    return ("$($Conf['GATE_BUILD_ONCE'])".Trim().ToLowerInvariant() -in @('1', 'true', 'yes', 'on'))
}

function Get-MmGateImageTag {
    # the gate's image tag for a commit tree: gate-<first 12 hex of the tree id>
    param([Parameter(Mandatory)] [string]$Tree)
    $t = "$Tree".Trim().ToLowerInvariant()
    if ($t -notmatch '^[0-9a-f]{40}$') { throw "T-1921: '$Tree' is not a git tree id" }
    return "gate-$($t.Substring(0, 12))"
}

function Get-MmGateImageIds {
    # service -> content id of marketmind/<service>:<Tag> (Get-MmImageContentId); throws when one is missing
    param([Parameter(Mandatory)] [string[]]$Services, [Parameter(Mandatory)] [string]$Tag)
    $ids = [ordered]@{}
    foreach ($svc in $Services) {
        $id = Get-MmImageContentId -Ref "marketmind/${svc}:$Tag"
        if (-not $id) { throw "T-1921: marketmind/${svc}:$Tag was not built" }
        $ids[$svc] = $id
    }
    return $ids
}

function Write-MmGateImageRecord {
    # local-data\gate-logs\<sha8>\images.txt: the tree, the tag and one "<service><TAB><content id>" line per image
    param([Parameter(Mandatory)] [string]$Path, [Parameter(Mandatory)] [string]$Tree, [Parameter(Mandatory)] [string]$Tag,
        [Parameter(Mandatory)] [System.Collections.IDictionary]$Ids)
    $lines = @('# T-1921: the images this gate tested; the deploy reuses marketmind/<service>:<sha8> only while its id matches', "tree`t$Tree", "tag`t$Tag")
    foreach ($svc in $Ids.Keys) { $lines += "$svc`t$($Ids[$svc])" }
    New-Item -ItemType Directory -Path (Split-Path $Path) -Force | Out-Null
    [System.IO.File]::WriteAllText($Path, (($lines -join "`n") + "`n"))
}

function Read-MmGateImageRecord {
    # images.txt -> @{ Tree; Tag; Ids (service -> id) }, or $null when there is no record
    param([Parameter(Mandatory)] [string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $rec = @{ Tree = ''; Tag = ''; Ids = @{} }
    foreach ($line in @(Get-Content -LiteralPath $Path)) {
        if ("$line" -match '^#' -or "$line" -notmatch "^([^\t]+)\t(.+)$") { continue }
        switch ($Matches[1]) {
            'tree' { $rec.Tree = $Matches[2].Trim() }
            'tag' { $rec.Tag = $Matches[2].Trim() }
            default { $rec.Ids[$Matches[1]] = $Matches[2].Trim() }
        }
    }
    return $rec
}

function Test-MmGateImageRecord {
    # Before a reuse of marketmind/<service>:<Sha8>: State 'none' (no gate record: the deploy as before), 'match' (every
    # service's image is the one the gate tested) or 'mismatch' (Detail says which; the caller rebuilds)
    param([Parameter(Mandatory)] [string]$LocalData, [Parameter(Mandatory)] [string]$Sha8, [Parameter(Mandatory)] [string[]]$Services)
    $rec = Read-MmGateImageRecord -Path (Join-Path $LocalData "gate-logs\$Sha8\images.txt")
    if (-not $rec) { return @{ State = 'none'; Detail = '' } }
    $bad = @()
    foreach ($svc in $Services) {
        $want = $rec.Ids[$svc]
        if (-not $want) { $bad += "$svc not in the gate's record"; continue }
        $have = Get-MmImageContentId -Ref "marketmind/${svc}:$Sha8"
        if ($have -ne $want) { $bad += "$svc is $(if ($have) { $have } else { 'missing' }), the gate tested $want" }
    }
    if ($bad) { return @{ State = 'mismatch'; Detail = ($bad -join '; ') } }
    return @{ State = 'match'; Detail = '' }
}
