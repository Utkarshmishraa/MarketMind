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
function docker {
    $global:Calls.Add(($args -join ' '))
    $global:LASTEXITCODE = 0
    $last = "$($args[-1])"
    if ($args[0] -eq 'version') { return 'linux/amd64' }
    if ($args[0] -eq 'image' -and $args[1] -eq 'inspect') {
        $r = $global:Refs[$last]; if (-not $r) { $global:LASTEXITCODE = 1; return }
        if ($args -contains '--platform') { if ($global:NoPlatform) { $global:LASTEXITCODE = 1; return }; return $r.Platform }
        return $r.Id
    }
    if ($args[0] -eq 'inspect') {
        $c = $global:Ctrs[$last]; if (-not $c) { return }
        if ("$($args[2])" -match 'State\.Running') { if ($c.Running) { return $c.Image }; return '' }
        if ("$($args[2])" -match 'compose\.image') { return $c.Label }
    }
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
    $global:Listing = @("marketmind/decisions|cccc3333|id1|$old", "marketmind/decisions|bbbb2222|id2|$old", "marketmind/decisions|eeee5555|id4|$old",
        "marketmind/decisions|aaaa1111|id3|$old", "marketmind/web|ffff6666|id5|$old")
    $out = (& (Join-Path $dockerDir 'Daily-Cleanup.ps1') -DryRun -Force -SmokeDir $smoke) | Out-String
    Check 'cleanup keeps the last good commit images' ($out -notmatch 'image marketmind/decisions:cccc3333')
    Check 'cleanup keeps the previous good commit images' ($out -notmatch 'image marketmind/decisions:bbbb2222' -and $out -notmatch 'image marketmind/decisions:eeee5555')
    Check 'cleanup removes an old commit outside the keep set' ($out -match 'image marketmind/decisions:aaaa1111' -and $out -match 'image marketmind/web:ffff6666')
} finally { Remove-Item -LiteralPath $smoke -Recurse -Force -ErrorAction SilentlyContinue }

if ($bad) { Write-Output "FAILED: $bad check(s)"; exit 1 }
Write-Output 'PASSED'
exit 0
