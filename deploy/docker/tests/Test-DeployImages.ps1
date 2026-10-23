#Requires -Version 5.1
# T-1416: commit-tagged images for an instant rollback. docker and wsl.exe are stubbed (functions win over programs), so
# nothing is built, tagged, started or removed and Docker Desktop is never needed.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DeployImages.ps1
$dockerDir = Split-Path $PSScriptRoot -Parent
. (Join-Path $dockerDir 'DeployImages.ps1')
$global:Images = @{}      # 'repo:tag' -> image id
$global:Calls = New-Object System.Collections.Generic.List[string]
$global:Listing = @()     # docker images --format rows for the cleanup
function docker {
    $global:Calls.Add(($args -join ' '))
    $global:LASTEXITCODE = 0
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

# 5. good-history and the daily cleanup: the last good and the previous good commits' images stay, however old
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
