#Requires -Version 5.1
# T-1416: commit-tagged images for an instant rollback. docker and wsl.exe are stubbed (functions win over programs), so
# nothing is built, tagged, started or removed and Docker Desktop is never needed.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DeployImages.ps1
$dockerDir = Split-Path $PSScriptRoot -Parent
. (Join-Path $dockerDir 'DeployImages.ps1')
. (Join-Path $dockerDir 'Environments.ps1')   # T-1575: production's container prefix
$prodName = (Get-MmEnvironment prod).name
$global:Images = @{}      # 'repo:tag' -> image id
$global:Calls = New-Object System.Collections.Generic.List[string]
$global:Listing = @()     # docker images --format rows for the cleanup
$global:Refs = @{}        # T-1550: image ref (tag or index id) -> @{ Id = OCI index id; Platform = platform manifest id }
$global:Ctrs = @{}        # T-1550: container name -> @{ Image = index id; Running = bool; Label = com.docker.compose.image }
$global:NoPlatform = $false   # the classic image store: no --platform inspect
$global:ComposeCpus = @{}     # T-3521: service -> the cpus compose.yaml gives it (none = no limit)
$global:ComposeJsonFails = $false
function docker {
    $global:Calls.Add(($args -join ' '))
    $global:LASTEXITCODE = 0
    $last = "$($args[-1])"
    if ($args[0] -eq 'version') { return 'linux/amd64' }
    if ($args[0] -eq 'exec') {   # T-4060: a read in a container: its stderr (an error record, like docker.exe's) or its lines
        if ($null -ne $global:ExecCalls) { $global:ExecCalls.Add(($args -join ' ')) }
        if ($global:ExecStderr) { Write-Error $global:ExecStderr; $global:LASTEXITCODE = 1; return }
        return $global:ExecLines
    }
    if ($args[0] -eq 'compose') {   # T-1707: `compose ... config --hash a,b` -> "<svc> <hash>" with this run's build stamp
        $f = [array]::IndexOf([string[]]$args, '--format')
        if ($f -ge 0) {   # T-3521: `compose ... config --format json a b` -> services with the cpus of $global:ComposeCpus
            if ($global:ComposeJsonFails) { Write-Error 'compose: config failed'; $global:LASTEXITCODE = 1; return }
            $svcs = @{}
            foreach ($s in @($args | Select-Object -Skip ($f + 2))) { $svcs["$s"] = if ($global:ComposeCpus.ContainsKey("$s")) { @{ cpus = $global:ComposeCpus["$s"] } } else { @{ image = "marketmind/${s}:prod" } } }
            return (@{ name = 'marketmind-prod'; services = $svcs } | ConvertTo-Json -Depth 5)
        }
        $i = [array]::IndexOf([string[]]$args, '--hash')
        # like compose: an unset MARKETMIND_BUILD_SHA is "required variable ... missing" on stderr (a terminating error
        # under -ErrorAction Stop in Windows PowerShell 5.1, which is how the 24 Oct deploy of 14f9eebe stopped)
        if (-not $env:MARKETMIND_BUILD_SHA) { Write-Error 'error while interpolating services.web.build.args.MARKETMIND_BUILD_SHA: required variable MARKETMIND_BUILD_SHA is missing a value'; $global:LASTEXITCODE = 1; return }
        foreach ($s in ("$($args[$i + 1])" -split ',')) { $h = $global:Hashes["$s@$env:MARKETMIND_BUILD_SHA"]; if ($h) { "$s $h" } }
        return
    }
    if ($args[0] -eq 'image' -and $args[1] -eq 'inspect') {
        $r = $global:Refs[$last]
        if (-not $r) { $global:LASTEXITCODE = 1; if ($global:InspectMissingIsError) { Write-Error "Error: No such image: $last" }; return }
        if ("$($args[3])" -match 'Config\.Env') { return $r.Env }
        if ($args -contains '--platform') { if ($global:NoPlatform) { $global:LASTEXITCODE = 1; return }; return $r.Platform }
        return $r.Id
    }
    if ($args[0] -eq 'inspect') {
        $c = $global:Ctrs[$last]
        if (-not $c) {   # T-2074: real docker, a removed container: "Error: No such object" on stderr, exit 1
            $global:LASTEXITCODE = 1
            if ($global:InspectMissingIsError) { Write-Error "Error: No such object: $last" }
            return
        }
        if ("$($args[2])" -match 'State\.Running') { if ($c.Running) { return $c.Image }; return '' }
        if ("$($args[2])" -match 'index \.Config\.Labels') { $global:LASTEXITCODE = 1; return }   # PowerShell 5.1 drops its quotes
        if ("$($args[2])" -match 'json \.Config\.Labels') { return (@{ 'com.docker.compose.image' = $c.Label; 'com.docker.compose.config-hash' = $c.Hash } | ConvertTo-Json -Compress) }
        if ("$($args[2])" -match 'Config\.Env') { return $c.Env }
        if ("$($args[2])" -match 'NanoCpus') { if ($c.NanoCpus) { return "$($c.NanoCpus)" }; return '0' }    }
    if ($args[0] -eq 'ps' -and $args[1] -eq '-q') {
        $svc = ("$($args -join ' ')" -replace '.*com\.docker\.compose\.service=(\S+).*', '$1')
        if ($global:Ctrs["marketmind-prod-$svc"] -and $global:Ctrs["marketmind-prod-$svc"].Running) { return "cid-$svc" }; return
    }
    if ($args[0] -eq 'image' -and $args[1] -eq 'ls') { if ($global:Images.ContainsKey("$($args[3])")) { return $global:Images["$($args[3])"] }; return }
    if ($args[0] -eq 'tag') { $global:Images["$($args[2])"] = $global:Images["$($args[1])"]; return }
    if ($args[0] -eq 'images') { return $global:Listing }
}
function wsl.exe { $global:LASTEXITCODE = 0 }
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }
. (Join-Path $dockerDir 'Services.ps1')   # T-1495: the one service list
$all = Get-MmServices

# 1. a rollback with every commit-tagged image present: retag only, never a build
$global:Images = @{}; foreach ($s in $all) { $global:Images["marketmind/${s}:aaaa1111"] = "id-$s-a"; $global:Images["marketmind/${s}:prod"] = "id-$s-b" }
$global:Calls.Clear()
$ok = Restore-MmShaImages -Services $all -Sha8 'aaaa1111'
Check 'all tags present: Restore returns true' ($ok -eq $true)
Check 'all tags present: every :prod now points at the commit image' (@($all | Where-Object { $global:Images["marketmind/${_}:prod"] -ne "id-$_-a" }).Count -eq 0)
Check 'all tags present: no build, no compose call' (@($global:Calls | Where-Object { $_ -match 'build|compose' }).Count -eq 0)
Check 'all tags present: one tag per service' (@($global:Calls | Where-Object { $_ -like 'tag *' }).Count -eq $all.Count)

# 2. one tag missing: nothing retagged, the caller builds
$global:Images.Remove('marketmind/jobs:aaaa1111'); $global:Images['marketmind/web:prod'] = 'id-web-b'; $global:Calls.Clear()
$ok = Restore-MmShaImages -Services $all -Sha8 'aaaa1111'
Check 'a missing tag: Restore returns false' ($ok -eq $false)
Check 'a missing tag: nothing retagged' (@($global:Calls | Where-Object { $_ -like 'tag *' }).Count -eq 0 -and $global:Images['marketmind/web:prod'] -eq 'id-web-b')
Check 'a one-service rollback needs only that service' ((Restore-MmShaImages -Services @('web') -Sha8 'aaaa1111') -eq $true)

# 3. after a build every :prod image is also tagged :<sha8>
$global:Images = @{}; foreach ($s in $all) { $global:Images["marketmind/${s}:prod"] = "id-$s-new" }
Save-MmShaTags -Services $all -Sha8 'bbbb2222'
Check 'build: each image tagged :<sha8>' (@($all | Where-Object { $global:Images["marketmind/${_}:bbbb2222"] -ne "id-$_-new" }).Count -eq 0)

# 4. Run-Docker -DryRun: REUSE when the tags of the commit exist, BUILD when not (HEAD of this checkout)
$head8 = Get-MmSha8 ((& git -C (Join-Path $dockerDir '..\..') rev-parse HEAD) | Out-String)
$global:Images = @{}; foreach ($s in $all) { $global:Images["marketmind/${s}:$head8"] = "id-$s" }
$out = (& (Join-Path $dockerDir 'Run-Docker.ps1') -Action up -ReuseImages -DryRun) | Out-String
Check "Run-Docker -ReuseImages -DryRun with tags: REUSE ($($out.Trim()))" ($out -match 'REUSE' -and $out -match $head8)
$global:Images.Remove("marketmind/ai:$head8")
$out = (& (Join-Path $dockerDir 'Run-Docker.ps1') -Action up -ReuseImages -DryRun) | Out-String
Check 'Run-Docker -ReuseImages -DryRun with a missing tag: BUILD' ($out -match 'BUILD' -and $out -notmatch 'REUSE')
$out = (& (Join-Path $dockerDir 'Run-Docker.ps1') -Action up -ReuseImages -DryRun -Service web) | Out-String
Check 'Run-Docker -ReuseImages -DryRun -Service web: REUSE' ($out -match 'REUSE')
$out = (& (Join-Path $dockerDir 'Run-Docker.ps1') -Action up -DryRun -Service web) | Out-String
Check 'Run-Docker -DryRun without -ReuseImages: BUILD (a deploy always builds)' ($out -match 'BUILD')
# T-2123: a web, a ideas and a full app plan never list the collector (its own project is named as untouched);
# the collector's plan is its own; naming it in an app up is refused
foreach ($case in @(@{ n = 'web'; s = @('web') }, @{ n = 'ideas'; s = @('ideas') }, @{ n = 'full app'; s = @() })) {
    $sv = $case.s
    $out = if ($sv.Count) { (& (Join-Path $dockerDir 'Run-Docker.ps1') -Action up -ReuseImages -DryRun -Service $sv) | Out-String }
           else { (& (Join-Path $dockerDir 'Run-Docker.ps1') -Action up -ReuseImages -DryRun) | Out-String }
    $listed = ($out -split 'untouched:')[0]
    Check "T-2123: the $($case.n) plan never lists collector ($($out.Trim()))" ($listed -notmatch 'collector' -and $out -match "untouched: collector \(project $prodName-feed\)")
}
$out = (& (Join-Path $dockerDir 'Run-Docker.ps1') -Action feed-up -ReuseImages -DryRun) | Out-String
Check "T-2123: the collector plan is the feed project's own ($($out.Trim()))" ($out -match '^DRY RUN feed-up [0-9a-f]{8} \(collector\)' -and $out -match 'untouched: the app project')
$msg = ''; try { & (Join-Path $dockerDir 'Run-Docker.ps1') -Action up -ReuseImages -DryRun -Service collector *> $null } catch { $msg = $_.Exception.Message }
Check "T-2123: an app up naming the collector is refused ($msg)" ($msg -like 'T-2123*deploy collector*')
# the services a full app deploy covers (Run-Docker and mm.ps1's check read the one rule) never hold the collector
. (Join-Path $dockerDir 'Services.ps1')
$appAll = Get-MmServices -Kind app
Check 'T-2123: the app project has no feed service' (($appAll -notcontains 'collector') -and ((Get-MmServices -Kind feed) -join ',') -eq 'collector')
Check 'T-2123: a full deploy covers no collector' (@(Get-MmDeployServices -AllServices $appAll -AiAlways $true) -notcontains 'collector')

# 5. T-1550 (23 Oct, four deploys of 7aa6bd1a rolled back): the post-deploy check vs compose's own recreate rule.
# The containerd store gives every build a new OCI index id (attestation), so an unchanged ai has a new "Id" while its
# platform manifest - what compose compares - stays the same. Live: ai:7aa6bd1a, :prod and :f314c097 had three index
# ids over one platform manifest 9a312341567e.
$rest = @($all | Where-Object { $_ -ne 'ai' })
function Set-Stack([string]$Sha8, [hashtable]$AiCtr) {
    $global:Refs = @{}; $global:Ctrs = @{}
    foreach ($s in $rest) {   # every other service: rebuilt and recreated on the new commit
        $global:Refs["marketmind/${s}:$Sha8"] = @{ Id = "idx-$s-new"; Platform = "plat-$s-new" }; $global:Refs["idx-$s-new"] = $global:Refs["marketmind/${s}:$Sha8"]
        $global:Ctrs["marketmind-prod-$s"] = @{ Image = "idx-$s-new"; Running = $true; Label = "plat-$s-new" }
    }
    $global:Refs['marketmind/ai:7aa6bd1a'] = @{ Id = 'idx-ai-0d82'; Platform = 'plat-ai-9a31' }   # this build's index
    $global:Refs['idx-ai-0d82'] = $global:Refs['marketmind/ai:7aa6bd1a']
    $global:Refs['idx-ai-dc69'] = @{ Id = 'idx-ai-dc69'; Platform = 'plat-ai-9a31' }              # the running one: same content
    $global:Refs['idx-ai-old'] = @{ Id = 'idx-ai-old'; Platform = 'plat-ai-old' }                 # really an older image
    if ($AiCtr) { $global:Ctrs['marketmind-prod-ai'] = $AiCtr }
}
$cover = Get-MmDeployServices -AllServices $all -AiAlways $true -AiRunning $false
Check 'coverage: a full deploy on an ai-always host covers ai and every other service' ((@($cover) -join ',') -eq ($all -join ','))
$cover = Get-MmDeployServices -AllServices $all -AiAlways $false -AiRunning $false
Check 'coverage: on demand with AI off, a full deploy leaves ai out (off stays off)' ($cover -notcontains 'ai' -and $cover.Count -eq $rest.Count)
$cover = Get-MmDeployServices -AllServices $all -AiAlways $false -AiRunning $true
Check 'coverage: on demand with AI running, a full deploy covers ai' ($cover -contains 'ai')
Check 'coverage: a one-service deploy covers only that service' ((@(Get-MmDeployServices -AllServices $all -Service @('web') -AiAlways $true) -join ',') -eq 'web')

# 5a. attempts 2 and 3: ai running, compose kept it (same content), new index id. The old Id rule called it NOT DEPLOYED.
Set-Stack '7aa6bd1a' @{ Image = 'idx-ai-dc69'; Running = $true; Label = 'plat-ai-9a31' }
$legacy = (& docker inspect -f '{{if .State.Running}}{{.Image}}{{end}}' marketmind-prod-ai) -ne (& docker image inspect -f '{{.Id}}' 'marketmind/ai:7aa6bd1a')
Check 'reproduced: the old index-id rule flags the unchanged ai (the 23 Oct false NOT DEPLOYED)' $legacy
$m = @(Get-MmShaMismatch -Sha8 '7aa6bd1a' -Prefix $prodName -Services $all)
Check "ai-always, ai kept with the same content: deployed ($($m -join '; '))" ($m.Count -eq 0)
# 5b. attempt 1: ai docker-stopped by hand, compose started it (same content)
Set-Stack '7aa6bd1a' @{ Image = 'idx-ai-dc69'; Running = $true; Label = 'plat-ai-9a31' }
Check 'ai-always, ai stopped by hand then started by the deploy: deployed' (@(Get-MmShaMismatch -Sha8 '7aa6bd1a' -Prefix $prodName -Services $all).Count -eq 0)
# 5c. ai really on an older image: still NOT DEPLOYED
Set-Stack '7aa6bd1a' @{ Image = 'idx-ai-old'; Running = $true; Label = 'plat-ai-old' }
$m = @(Get-MmShaMismatch -Sha8 '7aa6bd1a' -Prefix $prodName -Services $all)
Check "ai on a different image: NOT DEPLOYED ($($m -join '; '))" ($m.Count -eq 1 -and $m[0] -match 'marketmind-prod-ai does not run marketmind/ai:7aa6bd1a')
# 5d. ai-always and ai not running after the deploy: named (the old check only looked at running containers)
Set-Stack '7aa6bd1a' @{ Image = 'idx-ai-dc69'; Running = $false; Label = 'plat-ai-9a31' }
$m = @(Get-MmShaMismatch -Sha8 '7aa6bd1a' -Prefix $prodName -Services (Get-MmDeployServices -AllServices $all -AiAlways $true))
Check "ai-always, ai left stopped: NOT DEPLOYED ($($m -join '; '))" ($m.Count -eq 1 -and $m[0] -match 'marketmind-prod-ai is not running')
# 5e. on demand with AI off: ai is not covered, so a stopped or absent ai is fine
$m = @(Get-MmShaMismatch -Sha8 '7aa6bd1a' -Prefix $prodName -Services (Get-MmDeployServices -AllServices $all -AiAlways $false -AiRunning $false))
Check 'on demand, AI off: deployed without ai' ($m.Count -eq 0)
# 5f. on demand with AI running before the deploy: Run-Docker's ai-running probe and the covered list agree
Set-Stack '7aa6bd1a' @{ Image = 'idx-ai-dc69'; Running = $true; Label = 'plat-ai-9a31' }
$was = Test-MmAiRunning -Project 'marketmind-prod'
Check 'on demand, AI running: probe true and ai covered' ($was -and (Get-MmDeployServices -AllServices $all -AiRunning $was) -contains 'ai')
# 5g. classic image store (no index, no --platform): the plain Id decides
Set-Stack '7aa6bd1a' @{ Image = 'idx-ai-0d82'; Running = $true; Label = '' }
$global:NoPlatform = $true
Check 'classic store: the same image id is deployed' (@(Get-MmShaMismatch -Sha8 '7aa6bd1a' -Prefix $prodName -Services $all).Count -eq 0)
$global:Ctrs['marketmind-prod-ai'].Image = 'idx-ai-dc69'
Check 'classic store: a different image id is NOT DEPLOYED' (@(Get-MmShaMismatch -Sha8 '7aa6bd1a' -Prefix $prodName -Services $all).Count -eq 1)
$global:NoPlatform = $false
# 5h. the commit image missing altogether
Set-Stack '7aa6bd1a' @{ Image = 'idx-ai-dc69'; Running = $true; Label = 'plat-ai-9a31' }
$global:Refs.Remove('marketmind/web:7aa6bd1a')
$m = @(Get-MmShaMismatch -Sha8 '7aa6bd1a' -Prefix $prodName -Services $all)
Check "a missing commit image: NOT DEPLOYED ($($m -join '; '))" ($m.Count -eq 1 -and $m[0] -match 'marketmind/web:7aa6bd1a is missing')
$global:Refs = @{}; $global:Ctrs = @{}

# 6. good-history and the daily cleanup: the last good and the previous good commits' images stay, however old
$smoke = Join-Path ([IO.Path]::GetTempPath()) "mm-deployimages-test-$PID"
New-Item -ItemType Directory -Force -Path $smoke | Out-Null
try {
    Set-Content -LiteralPath (Join-Path $smoke 'last-good.txt') -Value 'cccc3333' -Encoding ascii
    # good-history.txt as post-deploy-smoke.sh writes it: newest first, one sha8 per line
    Set-Content -LiteralPath (Join-Path $smoke 'good-history.txt') -Value @('cccc3333', 'bbbb2222', 'aaaa1111') -Encoding ascii
    $keep = @(Get-MmKeepShas -SmokeDir $smoke -Count 3)
    Check "keep set = last good + newest 3 good ($($keep -join ','))" (($keep -join ',') -eq 'cccc3333,bbbb2222,aaaa1111')
    Set-Content -LiteralPath (Join-Path $smoke 'good-history.txt') -Value @('eeee5555', 'cccc3333', 'bbbb2222', 'aaaa1111') -Encoding ascii
    $keep = @(Get-MmKeepShas -SmokeDir $smoke -Count 3)
    Check 'an older good commit drops out of the keep set' ($keep -notcontains 'aaaa1111' -and $keep -contains 'eeee5555')
    $old = '2026-10-01 10:00:00 +0530 IST'
    $global:Listing = @("marketmind/ideas|cccc3333|id1|$old", "marketmind/ideas|bbbb2222|id2|$old", "marketmind/ideas|eeee5555|id4|$old",
        "marketmind/ideas|aaaa1111|id3|$old", "marketmind/web|ffff6666|id5|$old")
    $out = (& (Join-Path $dockerDir 'Daily-Cleanup.ps1') -DryRun -Force -SmokeDir $smoke) | Out-String
    Check 'cleanup keeps the last good commit images' ($out -notmatch 'image marketmind/ideas:cccc3333')
    Check 'cleanup keeps the previous good commit images' ($out -notmatch 'image marketmind/ideas:bbbb2222' -and $out -notmatch 'image marketmind/ideas:eeee5555')
    Check 'cleanup removes an old commit outside the keep set' ($out -match 'image marketmind/ideas:aaaa1111' -and $out -match 'image marketmind/web:ffff6666')
    # Pipeline 17 Nov 2026: the digest-pinned bases of compose.yaml / compose.feed.yaml stay, also after a good deploy
    # (-OlderThanLastGood); another unused image built before it still goes
    $pins = @(Get-MmPinnedBaseIds)
    Check "the recipes pin a python and a node base ($($pins -join ','))" ($pins.Count -eq 2)
    $fixture = Join-Path $smoke 'compose.fixture.yaml'
    Set-Content -LiteralPath $fixture -Value "x: |`n  FROM python:3.11-slim@sha256:$('a' * 64) AS source`n  FROM node:20@sha256:$('b' * 64)`n  FROM build" -Encoding ascii
    Check 'a pinned base is read as its 12-character image id' ((@(Get-MmPinnedBaseIds -ComposeFiles @($fixture)) -join ',') -eq "$('a' * 12),$('b' * 12)")
    $global:Listing = @("python|<none>|$($pins[0])|$old", "alpine|<none>|0123456789ab|$old")
    $out = (& (Join-Path $dockerDir 'Daily-Cleanup.ps1') -DryRun -Force -SmokeDir $smoke -KeepImageHours 0 -OlderThanLastGood) | Out-String
    Check 'cleanup keeps a pinned base image after a good deploy' ($out -notmatch 'image python:')
    Check 'cleanup still removes an unpinned unused image built before the last good deploy' ($out -match 'image alpine:')
} finally { Remove-Item -LiteralPath $smoke -Recurse -Force -ErrorAction SilentlyContinue }

# 7. T-1707: the main merge commit reuses the images of the develop commit with the same tree (fixture repository)
$fx = Join-Path ([IO.Path]::GetTempPath()) "mm-deployimages-tree-$PID"
New-Item -ItemType Directory -Force -Path $fx | Out-Null
try {
    foreach ($k in @(Get-ChildItem Env: | Where-Object { $_.Name -like 'GIT_*' } | ForEach-Object { $_.Name } | Select-Object -Unique)) { [Environment]::SetEnvironmentVariable($k, $null, 'Process') }
    $g = @('-C', $fx, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false')
    & git -C $fx init -q 2>$null | Out-Null
    Set-Content -LiteralPath (Join-Path $fx 'a.txt') -Value 'one' -Encoding ascii
    & git @g add a.txt; & git @g commit -q -m develop | Out-Null
    $dev = (& git -C $fx rev-parse HEAD).Trim(); $d8 = $dev.Substring(0, 8)
    $merge = (& git @g commit-tree "$dev^{tree}" -p $dev -m merge | Out-String).Trim(); $m8 = $merge.Substring(0, 8)
    Set-Content -LiteralPath (Join-Path $fx 'a.txt') -Value 'two' -Encoding ascii
    & git @g commit -q -am other | Out-Null
    $x = (& git -C $fx rev-parse HEAD).Trim(); $x8 = $x.Substring(0, 8)
    $global:Images = @{}; foreach ($s in $all) { $global:Images["marketmind/${s}:$d8"] = "id-$s-dev"; $global:Images["marketmind/${s}:$x8"] = "id-$s-x" }
    $global:Listing = @($all | ForEach-Object { "marketmind/${_}:$x8"; "marketmind/${_}:$d8"; "marketmind/${_}:prod" })
    Check 'old rule: the merge commit has no marketmind/<svc>:<sha8> of its own, so it was rebuilt' (-not (Test-MmShaImages -Services $all -Sha8 $m8))
    $twin = Find-MmSameTreeSha8 -Services $all -Repo $fx -FullSha $merge
    Check "same tree: the merge commit finds the develop images ($twin), not the other tree's" ($twin -eq $d8)
    $global:Calls.Clear()
    $ok = Restore-MmShaImages -Services $all -Sha8 $m8 -SourceSha8 $twin
    Check 'same-tree reuse: every image tagged :<merge sha8> and :prod from the develop build, no build' ($ok -and @($all | Where-Object { $global:Images["marketmind/${_}:$m8"] -ne "id-$_-dev" -or $global:Images["marketmind/${_}:prod"] -ne "id-$_-dev" }).Count -eq 0 -and @($global:Calls | Where-Object { $_ -match 'build' }).Count -eq 0)
    Check 'another tree: no twin (its own tag never counts)' ((Find-MmSameTreeSha8 -Services $all -Repo $fx -FullSha $x) -eq '')
    $global:Images.Remove("marketmind/jobs:$d8")
    Check 'a same-tree build missing one image: no twin (the caller builds)' ((Find-MmSameTreeSha8 -Services $all -Repo $fx -FullSha $merge) -eq '')
    # T-1810: the stamp is the container's environment (images carry none); a kept web container shows its own commit
    $global:Ctrs['marketmind-prod-web'] = @{ Image = 'i'; Running = $true; Env = @('NODE_ENV=production', "MARKETMIND_BUILD_SHA=$d8") }
    Check 'a kept web container reports the commit it was created with (its build stamp)' ((Get-MmContainerBuildSha 'marketmind-prod-web') -eq $d8)
    $global:Ctrs['marketmind-prod-web'] = @{ Image = 'i'; Running = $true; Env = @('NODE_ENV=production') }
    Check 'a container without a stamp reports none' ((Get-MmContainerBuildSha 'marketmind-prod-web') -eq '')
    $global:Ctrs.Remove('marketmind-prod-web')
} finally { Remove-Item -LiteralPath $fx -Recurse -Force -ErrorAction SilentlyContinue }

# 8. T-1707: a full up recreates only the services whose image content or compose config changed. Old rule: compose saw
# a new MARKETMIND_BUILD_SHA in every service's environment on every deploy and recreated all of them.
$global:Refs = @{}; $global:Ctrs = @{}; $global:Hashes = @{}
foreach ($s in $all) {
    $global:Refs["marketmind/${s}:prod"] = @{ Id = "idx-$s"; Platform = "plat-$s" }; $global:Refs["idx-$s-run"] = @{ Id = "idx-$s-run"; Platform = "plat-$s" }
    $global:Ctrs["marketmind-prod-$s"] = @{ Image = "idx-$s-run"; Running = $true; Env = @('MM_LOG_FORMAT=text', 'MARKETMIND_BUILD_SHA=aaaa1111'); Hash = "h-$s" }
    $global:Hashes["$s@aaaa1111"] = "h-$s"; $global:Hashes["$s@bbbb2222"] = "h-$s-new-stamp"
}
$global:Refs['marketmind/web:prod'] = @{ Id = 'idx-web-new'; Platform = 'plat-web-new' }    # web rebuilt with new content
$global:Hashes['trades@aaaa1111'] = 'h-trades-config-changed'                               # compose config of trades changed
$global:Ctrs['marketmind-prod-jobs'].Running = $false                                         # jobs not running
$env:MARKETMIND_BUILD_SHA = 'bbbb2222'
$plan = Get-MmRestartPlan -Services $all -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose', '--project-name', $prodName)
Check "restart plan: recreate web (image), trades (config), jobs (not running): $($plan.Recreate -join ',')" ((@($plan.Recreate) -join ',') -eq (@($all | Where-Object { $_ -in @('web', 'trades', 'jobs') }) -join ','))
Check "restart plan: every other service kept running: $($plan.Keep -join ',')" ((@($plan.Keep) -join ',') -eq (@($all | Where-Object { $_ -notin @('web', 'trades', 'jobs') }) -join ','))
Check 'restart plan: the deploy''s own build stamp is restored after the hash runs' ($env:MARKETMIND_BUILD_SHA -eq 'bbbb2222')
# T-1707 follow-up (24 Oct): the deploy line names each recreated service's reason; the old line ended every planned
# deploy with "(-RestartAll recreates every service)", read as if -RestartAll had been passed
Check "restart plan: reasons web=new image, trades=compose config changed, jobs=not running" ($plan.Why['web'] -eq 'new image' -and $plan.Why['trades'] -eq 'compose config changed' -and $plan.Why['jobs'] -eq 'not running')
$line = Format-MmRestartLine -Plan $plan
Check "restart line names the reasons and the kept services: $line" ($line -like 'T-1707: recreate web (new image), trades (compose config changed), jobs (not running); kept running (same image and config): *ideas*' -and $line -notmatch 'RestartAll' -and $line -notmatch 'Every image is new')
$allNew = @{ Recreate = @('web', 'broker', 'ideas'); Keep = @(); Why = @{ web = 'new image'; broker = 'new image'; ideas = 'new image' } }
$line = Format-MmRestartLine -Plan $allNew
Check "restart line: every image new says why (the core/ code, web inputs changed, T-2634): $line" ($line -match 'kept running \(same image and config\): none\.' -and $line -match 'Every image is new: each Python image holds the core/ code' -and $line -notmatch 'commit stamp')
$runDocker = Get-Content -LiteralPath (Join-Path $dockerDir 'Run-Docker.ps1') -Raw
Check 'Run-Docker prints the plan through Format-MmRestartLine and -RestartAll only when given' ($runDocker -match 'Write-Host \(Format-MmRestartLine -Plan \$restart\)' -and $runDocker -notmatch '\(-RestartAll recreates every service\)' -and $runDocker -match "T-1707: -RestartAll given: every service is recreated")
$mm = Get-Content -LiteralPath (Join-Path (Split-Path $dockerDir -Parent | Split-Path -Parent) 'scripts\mm.ps1') -Raw
Check 'mm deploy passes -RestartAll only when the owner typed it' (([regex]::Matches($mm, "'-RestartAll'")).Count -eq 3 -and $mm -match "if \(\`$RestartAll\) \{ \`$a \+= '-RestartAll' \}" -and $mm -match "\`$restartAll = @\(\`$opt\.Rest\) -contains '-RestartAll'")
$global:Hashes = @{}
$plan = Get-MmRestartPlan -Services @('ideas') -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose')
Check 'restart plan: a config hash compose cannot give = recreate (never keep on doubt)' ((@($plan.Recreate) -join ',') -eq 'ideas')
$global:Hashes = @{ 'ideas@aaaa1111' = 'h-ideas' }
$global:Ctrs['marketmind-prod-ideas'].Env = @('MM_LOG_FORMAT=text')   # 24 Oct: the ai container carries no build stamp
$env:MARKETMIND_BUILD_SHA = 'bbbb2222'
$plan = Get-MmRestartPlan -Services @('ideas') -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose')
Check 'restart plan: a container with no build stamp is recreated and the deploy stamp survives (deploy of 14f9eebe stopped here)' ((@($plan.Recreate) -join ',') -eq 'ideas' -and $env:MARKETMIND_BUILD_SHA -eq 'bbbb2222')
Remove-Item Env:\MARKETMIND_BUILD_SHA

# 8b. T-2074: after `mm rest` (Run-Docker -Action down) the containers do not exist. Real docker then writes "Error: No
# such object" to stderr, which Run-Docker's ErrorAction Stop turned into a terminating error in Windows PowerShell 5.1
# (mm start stopped on 26 Oct 19:58). The stub does the same; a removed container must read as "not running".
$global:InspectMissingIsError = $true
$global:Ctrs.Remove('marketmind-prod-ideas')
$savedEap = $ErrorActionPreference; $ErrorActionPreference = 'Stop'
$plan = $null; $planErr = ''
try { $plan = Get-MmRestartPlan -Services @('ideas') -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose') } catch { $planErr = "$_" }
Check "removed container after mm rest: restart plan recreates it as 'not running' ($planErr)" (-not $planErr -and (@($plan.Recreate) -join ',') -eq 'ideas' -and $plan.Why['ideas'] -eq 'not running')
$m = @(); $mErr = ''
try { $m = @(Get-MmShaMismatch -Sha8 'aaaa1111' -Prefix $prodName -Services @('ideas')) } catch { $mErr = "$_" }
Check "removed container: the deploy check names it not running ($mErr)" (-not $mErr -and $m.Count -eq 1 -and $m[0] -match 'is not running')
# 8c. T-3521 (13 Nov 23:20: `mm deploy 987fd0c69` while the stack rested: NOT DEPLOYED, every service "not running", then
# rolled back): Run-Docker reads each service's running commit (Get-MmContainerBuildSha) before the build to reuse its
# image; on a removed container that read threw under ErrorAction Stop, so the up never ran. Every docker read the up
# path makes on a container or image that does not exist answers empty, under the caller's Stop, and leaves it Stop.
$readErr = ''
try {
    $stamp = Get-MmContainerBuildSha 'marketmind-prod-ideas'
    $labelRead = Get-MmContainerLabel 'marketmind-prod-ideas' 'com.docker.compose.config-hash'
    $kept = Test-MmKeptRunning -Name 'marketmind-prod-ideas' -Since (Get-Date)
    $img = Get-MmImageContentId 'marketmind/ideas:nosuch1'
} catch { $readErr = "$_" }
Check "resting stack: reads of a removed container or a missing image answer empty, never throw ($readErr)" (-not $readErr -and $stamp -eq '' -and $labelRead -eq '' -and $kept -eq $false -and $img -eq '')
Check 'resting stack: the caller keeps its ErrorAction Stop' ($ErrorActionPreference -eq 'Stop')
$ErrorActionPreference = $savedEap; $global:InspectMissingIsError = $false
# the up path's own read of the running commits: in Run-Docker it runs before any build or start (the place it threw)
$rdUp = Get-Content -LiteralPath (Join-Path $dockerDir 'Run-Docker.ps1') -Raw
Check 'Run-Docker: the running-commit read is the one hardened helper (no unguarded docker inspect of its own)' ($rdUp.Contains('(Get-MmContainerBuildSha "$Project-$svc")') -and $rdUp.IndexOf('(Get-MmContainerBuildSha "$Project-$svc")') -lt $rdUp.IndexOf('Get-MmRestartPlan -Services'))
# every DeployImages.ps1 function that reads docker inspect / image inspect output without its own try sets Continue
$diText = Get-Content -LiteralPath (Join-Path $dockerDir 'DeployImages.ps1') -Raw
$unguarded = @()
foreach ($fm in [regex]::Matches($diText, '(?ms)^function (\S+) \{(.*?)^\}')) {
    $body = $fm.Groups[2].Value
    if ($body -match '& docker (image )?inspect' -and $body -notmatch "\`$ErrorActionPreference = 'Continue'" -and $body -notmatch 'try \{ "\$\(& docker inspect') { $unguarded += $fm.Groups[1].Value }
}
Check "every docker inspect read in DeployImages.ps1 is safe under Stop ($($unguarded -join ', '))" ($unguarded.Count -eq 0)

# 8d. T-3521: services stopped by hand (docker stop) are recreated as not running; a running one whose CPU limit was set
# by hand (docker update --cpus 1) keeps no hand limit after a deploy (no config hash sees it); jobs' limit is the
# watchdog's (market time, T-3522), so never a reason; compose that cannot say = recreate (never keep on doubt).
$global:Refs = @{}; $global:Ctrs = @{}
foreach ($s in @('web', 'ideas', 'jobs', 'ai')) {
    $global:Refs["marketmind/${s}:prod"] = @{ Id = "idx-$s"; Platform = "plat-$s" }
    $global:Refs["idx-$s"] = @{ Id = "idx-$s"; Platform = "plat-$s" }
    $global:Ctrs["marketmind-prod-$s"] = @{ Image = "idx-$s"; Running = $true; Env = @('MARKETMIND_BUILD_SHA=dddd4444'); Hash = "h-$s"; NanoCpus = 0 }
}
$global:Hashes = @{ 'web@dddd4444' = 'h-web'; 'ideas@dddd4444' = 'h-ideas'; 'jobs@dddd4444' = 'h-jobs'; 'ai@dddd4444' = 'h-ai' }
$global:ComposeCpus = @{ web = 1; ideas = 4; jobs = 8 }
$global:Ctrs['marketmind-prod-web'].NanoCpus = 1000000000
$global:Ctrs['marketmind-prod-ideas'].NanoCpus = 1000000000    # 1 CPU by hand; compose says 4
$global:Ctrs['marketmind-prod-jobs'].NanoCpus = 18000000000    # the watchdog's off-market limit
$global:Ctrs['marketmind-prod-ai'].Running = $false            # docker stop by hand
$savedEap = $ErrorActionPreference; $ErrorActionPreference = 'Stop'
$plan = $null; $planErr = ''
try { $plan = Get-MmRestartPlan -Services @('web', 'ideas', 'jobs', 'ai') -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose') } catch { $planErr = "$_" }
$ErrorActionPreference = $savedEap
Check "hand-stopped and hand-limited: recreate ideas (1 CPU by hand) and ai (stopped); keep web and jobs ($planErr $(@($plan.Recreate) -join ','))" (-not $planErr -and (@($plan.Recreate) -join ',') -eq 'ideas,ai' -and (@($plan.Keep) -join ',') -eq 'web,jobs' -and $plan.Why['ideas'] -like 'CPU limit 1 set by hand, compose says 4' -and $plan.Why['ai'] -eq 'not running')
$global:ComposeJsonFails = $true
$plan = Get-MmRestartPlan -Services @('web', 'jobs') -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose')
Check 'compose cannot give the CPU limits: recreate (never keep on doubt); jobs still kept' ((@($plan.Recreate) -join ',') -eq 'web' -and $plan.Why['web'] -eq 'CPU limit not comparable' -and (@($plan.Keep) -join ',') -eq 'jobs')
$global:ComposeJsonFails = $false; $global:ComposeCpus = @{}
$global:Refs = @{}; $global:Ctrs = @{}; $global:Hashes = @{}

# 9. T-1707: the one backtest line of the deploy summary
Check 'backtest line: ideas/jobs not restarted = no' ((Format-MmBacktestLine -Covered $false) -eq 'backtest fingerprint changes: no (neither ideas nor jobs was restarted)')
Check 'backtest line: stale check exit 3 = yes, with its reason' ((Format-MmBacktestLine -Covered $true -CheckLine 'backtest cache STALE: latest complete run is for version a, this code computes b' -CheckExit 3) -like 'backtest fingerprint changes: yes (backtest cache STALE: *')
Check 'backtest line: CURRENT = no' ((Format-MmBacktestLine -Covered $true -CheckLine 'backtest cache CURRENT: built for v1' -CheckExit 0) -like 'backtest fingerprint changes: no (*CURRENT*')
Check 'backtest line: no jobs service = unknown' ((Format-MmBacktestLine -Covered $true -HasJobs $false) -like '*unknown (the jobs service is not running)')

# 10. T-2508: an up of the project's whole set removes its orphans; a named-service up never does. Fails on the old code:
# the local copy's up named its whole dev set and ran 'up --no-deps <services>' with no --remove-orphans, so the
# pre-rename marketmind-dev-decisions and -server kept running beside ideas and broker.
$devSet = @(Get-MmServices -Kind dev)
Check 'whole dev set: --remove-orphans, its services named' ((Get-MmUpArgs -Service $devSet -WholeSet) -join ' ' -eq "up --detach --no-build --no-deps --remove-orphans $($devSet -join ' ')")
Check 'full prod up (-RestartAll): --remove-orphans, no service named' ((Get-MmUpArgs -WholeSet) -join ' ' -eq 'up --detach --no-build --remove-orphans')
Check 'restart plan of a full deploy: --remove-orphans with the changed services' ((Get-MmUpArgs -Service @('ideas') -WholeSet) -join ' ' -eq 'up --detach --no-build --no-deps --remove-orphans ideas')
Check 'named services (hotfix, -Service): never --remove-orphans' (-not ((Get-MmUpArgs -Service @('web')) -contains '--remove-orphans') -and (Get-MmUpArgs -Service @('web')) -join ' ' -eq 'up --detach --no-build --no-deps web')
# the wiring: the whole-set flag is taken before the dev stack names its set, and every app up goes through the one rule
# (the collector's own project keeps its own 'feed-up' words and is never part of an app up)
$rdText = Get-Content -LiteralPath (Join-Path $dockerDir 'Run-Docker.ps1') -Raw
$flagAt = $rdText.IndexOf('$WholeSetUp = $Service.Count -eq 0'); $devAt = $rdText.IndexOf('$Service = $DevServices')
Check 'Run-Docker: the whole-set flag is read before the dev default names the dev set' ($flagAt -ge 0 -and $devAt -gt $flagAt)
$upBlock = $rdText.Substring($rdText.IndexOf("        'up' {"), $rdText.IndexOf("        'down' {") - $rdText.IndexOf("        'up' {"))
Check 'Run-Docker: every app up takes its words from Get-MmUpArgs (no hand-written up)' (([regex]::Matches($upBlock, 'Get-MmUpArgs')).Count -eq 3 -and $upBlock -notmatch "@\('up', '--detach'")
Check 'Run-Docker: the dev whole-set up passes -WholeSet' ($upBlock -match 'Get-MmUpArgs -Service \$Service -WholeSet\b')

# 11. T-2633 (5 Nov: every full deploy rebuilt every image and the restart plan then had nothing to keep unless the build
# cache happened to give byte-identical layers; ai was recreated on every deploy for "no build stamp to compare").
# Old code: no per-service input fingerprint, every image built; a stamp-less container always recreated.
$fx = Join-Path ([IO.Path]::GetTempPath()) "mm-deployimages-inputs-$PID"
New-Item -ItemType Directory -Force -Path $fx | Out-Null
try {
    foreach ($k in @(Get-ChildItem Env: | Where-Object { $_.Name -like 'GIT_*' } | ForEach-Object { $_.Name } | Select-Object -Unique)) { [Environment]::SetEnvironmentVariable($k, $null, 'Process') }
    $g = @('-C', $fx, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false', '-c', 'core.autocrlf=false')
    & git -C $fx init -q 2>$null | Out-Null
    function Put([string]$rel, [string]$text) { $p = Join-Path $fx $rel; New-Item -ItemType Directory -Force -Path (Split-Path $p) | Out-Null; Set-Content -LiteralPath $p -Value $text -Encoding ascii }
    function Commit([string]$msg) { & git @g add -A; & git @g commit -q -m $msg | Out-Null; return (& git -C $fx rev-parse HEAD).Trim() }
    Put 'core/web/page.js' 'one'; Put 'core/config/a.yaml' 'one'; Put 'core/ideas/x.py' 'one'; Put 'core/ideas/tests/test_x.py' 'one'
    Put 'core/docs/BOARD.md' 'one'; Put 'ai/src/r.py' 'one'; Put 'ai/pyproject.toml' 'one'; Put 'docs/designs/ux-register.json' 'one'
    Put 'docs/notes.md' 'one'; Put 'deploy/docker/compose.yaml' 'one'; Put 'deploy/docker/Run-Docker.ps1' 'one'; Put 'scripts/tool.py' 'one'
    Put 'deploy/docker/context-paths.txt' "core`nai/src`nai/pyproject.toml`nre:^docs/designs/ux-register\.json$"
    $c = [ordered]@{}
    $c.base = Commit 'base'
    Put 'core/web/page.js' 'two'; $c.web = Commit 'web only'
    Put 'core/ideas/tests/test_x.py' 'two'; Put 'core/docs/BOARD.md' 'two'; Put 'docs/notes.md' 'two'; Put 'scripts/tool.py' 'two'; $c.neutral = Commit 'tests, board, notes, tooling'
    Put 'core/ideas/x.py' 'two'; $c.ideas = Commit 'ideas code'
    Put 'core/config/a.yaml' 'two'; $c.config = Commit 'config'
    Put 'ai/src/r.py' 'two'; $c.ai = Commit 'ai code'
    Put 'deploy/docker/compose.yaml' 'two'; $c.compose = Commit 'compose'
    Put 'docs/designs/ux-register.json' 'two'; $c.register = Commit 'runtime design register'
    $expect = [ordered]@{ web = 'web'; neutral = ''; ideas = 'ideas'; config = 'web,ideas'; ai = 'ai'; compose = 'web,ideas,ai'; register = 'ideas' }
    $names = @($c.Keys)
    for ($i = 1; $i -lt $names.Count; $i++) {
        $now = $c[$names[$i]]; $before = $c[$names[$i - 1]]
        $changed = @(@('web', 'ideas', 'ai') | Where-Object { (Get-MmImageInputs -Service $_ -Repo $fx -FullSha $now) -ne (Get-MmImageInputs -Service $_ -Repo $fx -FullSha $before) })
        Check "inputs: a '$($names[$i])' commit changes the images of [$($expect[$names[$i]])] (got [$($changed -join ',')])" (($changed -join ',') -eq $expect[$names[$i]])
    }
    Check 'inputs: every Python service shares one recipe (trades = ideas = jobs)' ((Get-MmImageInputs -Service trades -Repo $fx -FullSha $c.ideas) -eq (Get-MmImageInputs -Service jobs -Repo $fx -FullSha $c.ideas))
    Check 'inputs: a commit without context-paths.txt cannot be told (empty = build)' ((Get-MmImageInputs -Service web -Repo $fx -FullSha '0000000000000000000000000000000000000000') -eq '')

    # the deploy of the 'ideas' commit while every service runs the 'web' commit: web and ai keep their images, the
    # Python images are built
    $run8 = Get-MmSha8 $c.web; $new8 = Get-MmSha8 $c.ideas
    $global:Images = @{}; foreach ($s in $all) { $global:Images["marketmind/${s}:$run8"] = "id-$s-run"; $global:Images["marketmind/${s}:prod"] = "id-$s-run" }
    $runs = @{}; foreach ($s in $all) { $runs[$s] = @($run8, '') }
    $global:Calls.Clear()
    $res = Restore-MmUnchangedImages -Services $all -Repo $fx -FullSha $c.ideas -Candidates $runs -Tag 'prod'
    $py = @($all | Where-Object { $_ -notin @('web', 'ai') })
    Check "reuse: web and ai reused from the running commit ($($res.Reused -join ','))" ((@($res.Reused) -join ',') -eq (@($all | Where-Object { $_ -in @('web', 'ai') }) -join ',') -and $res.From['web'] -eq $run8)
    Check 'reuse: their :<new sha8> is the running image (the restart plan keeps the container)' ($global:Images["marketmind/web:$new8"] -eq 'id-web-run' -and $global:Images["marketmind/ai:$new8"] -eq 'id-ai-run' -and $global:Images['marketmind/web:prod'] -eq 'id-web-run')
    Check 'reuse: no Python image is tagged for the new commit (they are built)' (@($py | Where-Object { $global:Images.ContainsKey("marketmind/${_}:$new8") }).Count -eq 0)
    Check 'reuse: no build and no compose call' (@($global:Calls | Where-Object { $_ -match 'build|compose' }).Count -eq 0)
    $line = Format-MmInputsLine -Result $res -Build $py
    Check "reuse line names the reused and the built images: $line" ($line -like "T-2633: image inputs unchanged, image reused (no build): web (from $run8), ai (from $run8); building: *ideas*")
    # a running commit whose image is gone: built, never guessed
    $global:Images.Remove("marketmind/ai:$run8"); $global:Images.Remove("marketmind/ai:$new8")
    $res = Restore-MmUnchangedImages -Services @('ai') -Repo $fx -FullSha $c.ideas -Candidates $runs
    Check 'reuse: the running image missing = build' (@($res.Reused).Count -eq 0)
    # the running commit has other inputs (ai changed): built
    $global:Images["marketmind/ai:$(Get-MmSha8 $c.config)"] = 'id-ai-cfg'
    $res = Restore-MmUnchangedImages -Services @('ai', 'web') -Repo $fx -FullSha $c.ai -Candidates @{ ai = @((Get-MmSha8 $c.config)); web = @() }
    Check 'reuse: other inputs or no running commit = build' (@($res.Reused).Count -eq 0)
} finally { Remove-Item -LiteralPath $fx -Recurse -Force -ErrorAction SilentlyContinue }

# 11b. T-2633: the ai container carries no build stamp (its config never names it); with the same image and the same
# config hash under this deploy's stamp it keeps running. Old code: recreated on every full deploy.
$global:Refs = @{ 'marketmind/ai:prod' = @{ Id = 'idx-ai'; Platform = 'plat-ai' }; 'idx-ai-run' = @{ Id = 'idx-ai-run'; Platform = 'plat-ai' } }
$global:Ctrs = @{ 'marketmind-prod-ai' = @{ Image = 'idx-ai-run'; Running = $true; Env = @('HOME=/tmp'); Hash = 'h-ai' } }
$global:Hashes = @{ 'ai@cccc3333' = 'h-ai' }
$env:MARKETMIND_BUILD_SHA = 'cccc3333'
$plan = Get-MmRestartPlan -Services @('ai') -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose')
Check "restart plan: an unchanged stamp-less ai keeps running ($($plan.Recreate -join ','))" ((@($plan.Keep) -join ',') -eq 'ai' -and @($plan.Recreate).Count -eq 0 -and $env:MARKETMIND_BUILD_SHA -eq 'cccc3333')
$global:Hashes = @{ 'ai@cccc3333' = 'h-ai-changed' }
$plan = Get-MmRestartPlan -Services @('ai') -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose')
Check 'restart plan: a stamp-less ai whose config changed is recreated' ((@($plan.Recreate) -join ',') -eq 'ai' -and $plan.Why['ai'] -eq 'compose config changed')
Remove-Item Env:\MARKETMIND_BUILD_SHA
$plan = Get-MmRestartPlan -Services @('ai') -Prefix $prodName -Tag 'prod' -ComposeArgs @('compose')
Check 'restart plan: no stamp at all = recreate (never keep on doubt)' ((@($plan.Recreate) -join ',') -eq 'ai' -and $plan.Why['ai'] -eq 'no build stamp to compare')
$global:Refs = @{}; $global:Ctrs = @{}; $global:Hashes = @{}

# 12. T-4060 (17 Nov 16:18, 19:30, 19:33 IST): a deploy and two starts ended "FAILED (Run-Docker exit 1)" with every
# service healthy. After the up, Run-Docker asked the jobs container when the queued rebuild starts with an inline
# `python -c "..."`; Windows PowerShell 5.1 drops those quotes on the way to docker.exe, Python wrote a SyntaxError on
# stderr and, under Run-Docker's ErrorAction Stop, `2>&1` made that line a terminating error. Old code: the read threw.
$global:ExecCalls = New-Object System.Collections.Generic.List[string]
$global:ExecStderr = '  File "<string>", line 1'
$threw = $false
try { & { $ErrorActionPreference = 'Stop'; $null = (& docker exec jobs sh -c 'x' 2>&1 | Select-Object -Last 1) } } catch { $threw = $true }
Check 'the old read: a stderr line under ErrorAction Stop ends the run (what broke the start)' $threw
$read = $null; $threw = $false
try { & { $ErrorActionPreference = 'Stop'; $script:read = Get-MmJobsLine -Container 'marketmind-prod-jobs' -Words @('python', '-m', 'jobs.cli', 'rebuild-wait') } } catch { $threw = $true }
Check 'jobs read: a stderr line and a failed command never end the up' (-not $threw -and $read.Exit -eq 1 -and $read.Line -like '*line 1*')
Check 'jobs read: plain words, the image folder by -w, no shell and no quotes' ($global:ExecCalls[-1] -eq 'exec -w /opt/core marketmind-prod-jobs python -m jobs.cli rebuild-wait')
Check 'rebuild wait line: a failed read is said in plain words' ((Format-MmRebuildWaitLine -Line $read.Line -Exit $read.Exit) -eq 'Backtest: when the rebuild starts could not be read from the jobs service (exit 1); its log says it (docker logs of the jobs service).')
$global:ExecStderr = ''; $global:ExecLines = @('2026-11-17 a log line', 'the rebuild starts at about 03:30 (no deploy for 2 hours)', '')
$read = Get-MmJobsLine -Container 'marketmind-prod-jobs' -Words @('python', '-m', 'jobs.cli', 'rebuild-wait')
Check 'jobs read: the last non-empty line and exit 0' ($read.Exit -eq 0 -and $read.Line -eq 'the rebuild starts at about 03:30 (no deploy for 2 hours)')
Check 'rebuild wait line: the line the jobs service gave' ((Format-MmRebuildWaitLine -Line $read.Line -Exit 0) -eq 'Backtest: the rebuild starts at about 03:30 (no deploy for 2 hours).')
# the wiring: every read Run-Docker makes in the jobs container after the up goes through the one helper; none is a
# `docker exec` of its own, and none passes an inline program in double quotes
$afterUp = $rdText.Substring($rdText.IndexOf('$scheduler = @(& docker ps'))
Check 'Run-Docker: after the up, no docker exec of its own' ($afterUp -notmatch '&\s*docker\s+exec')
Check 'Run-Docker: the three jobs reads use Get-MmJobsLine' (([regex]::Matches($afterUp, 'Get-MmJobsLine -Container \$scheduler')).Count -eq 3)
Check 'Run-Docker: no inline python program in quotes for docker' ($rdText -notmatch 'docker[^\r\n]*python -c "')

# 13. T-4154 (19 Nov 2026): a failed start says why. Old code: "start of <sha> FAILED (Run-Docker exit 1)" and nothing
# else whenever Run-Docker's reason carried none of the filter's words.
$throwLines = @('Container marketmind-prod-web  Creating', 'D:\MarketMind\deploy\docker\Run-Docker.ps1 : The gate evidence of 1234abcd is not there: nothing was started',
                'At line:1 char:1', '+ & D:\MarketMind\deploy\docker\Run-Docker.ps1 -Action up', '+ ~~~~~~~~~~~~~', '    + CategoryInfo          : NotSpecified', '    + FullyQualifiedErrorId : Run-Docker.ps1')
Check 'failure reason: the first line that names the failure, never the stack' ((Get-MmFailureReason -Lines $throwLines) -eq 'D:\MarketMind\deploy\docker\Run-Docker.ps1 : The gate evidence of 1234abcd is not there: nothing was started')
Check 'failure reason: no telling word = the last plain line' ((Get-MmFailureReason -Lines @('Container a  Started', 'dependency web did not come up', '    + CategoryInfo : x')) -eq 'dependency web did not come up')
Check 'failure reason: nothing printed = empty' ((Get-MmFailureReason -Lines @()) -eq '' -and (Get-MmFailureReason -Lines @('', '   ')) -eq '')
Check 'failure reason: at most 300 characters' ((Get-MmFailureReason -Lines @('error: ' + ('x' * 500))).Length -eq 300)
$mmText = Get-Content -LiteralPath (Join-Path $dockerDir '..\..\scripts\mm.ps1') -Raw
$startDesired = $mmText.Substring($mmText.IndexOf('function StartDesired'), $mmText.IndexOf('function BrowserSmoke') - $mmText.IndexOf('function StartDesired'))
Check 'start-desired: a failed start prints the reason from all of Run-Docker''s lines' ($startDesired -match '\$all\.Add\(' -and $startDesired -match 'Get-MmFailureReason -Lines \$all\.ToArray\(\)' -and $startDesired -match 'FAILED \(Run-Docker exit \$code\)\$\(if \(\$why\)')

if ($bad) { Write-Output "FAILED: $bad check(s)"; exit 1 }
Write-Output 'PASSED'
exit 0
