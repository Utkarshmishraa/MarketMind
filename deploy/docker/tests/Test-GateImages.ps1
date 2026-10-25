#Requires -Version 5.1
# T-1921: build once, test the artifact. The switch, the gate's image tag, the image record the gate writes and the
# check the deploy makes before it reuses an image. docker is stubbed (a function wins over the program), so nothing is
# built, tagged or removed and Docker Desktop is never needed.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-GateImages.ps1
$dockerDir = Split-Path $PSScriptRoot -Parent
. (Join-Path $dockerDir 'DeployImages.ps1')
. (Join-Path $dockerDir 'GateImages.ps1')
. (Join-Path $dockerDir 'MarketHoursHold.ps1')   # Read-MmOpsConf
$global:ImageIds = @{}   # image ref -> content id
function docker {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'version') { return 'linux/amd64' }
    if ($args[0] -eq 'image' -and $args[1] -eq 'inspect') {
        $id = $global:ImageIds["$($args[-1])"]; if (-not $id) { $global:LASTEXITCODE = 1; return }; return $id
    }
    $global:LASTEXITCODE = 1
}
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }

# 1. the switch: off unless deploy\ops.conf says 1/true/yes/on; the committed default is off (the old path)
Check 'switch: missing = off' (-not (Test-MmGateBuildOnce -Conf @{}))
Check 'switch: 0 = off' (-not (Test-MmGateBuildOnce -Conf @{ GATE_BUILD_ONCE = '0' }))
Check 'switch: 1 = on' (Test-MmGateBuildOnce -Conf @{ GATE_BUILD_ONCE = ' 1 ' })
Check 'switch: anything else = off' (-not (Test-MmGateBuildOnce -Conf @{ GATE_BUILD_ONCE = 'maybe' }))
$conf = Read-MmOpsConf -Path (Join-Path $dockerDir '..\ops.conf')
Check "switch: deploy\ops.conf ships it off (GATE_BUILD_ONCE='$($conf['GATE_BUILD_ONCE'])')" ($conf.ContainsKey('GATE_BUILD_ONCE') -and -not (Test-MmGateBuildOnce -Conf $conf))

# 2. the tag comes from the git tree (a merge commit with the same files gets the same tag)
$tree = '0123456789abcdef0123456789abcdef01234567'
Check 'tag: gate-<first 12 hex of the tree>' ((Get-MmGateImageTag -Tree $tree.ToUpperInvariant()) -ceq 'gate-0123456789ab')
$threw = $false; try { Get-MmGateImageTag -Tree 'HEAD' | Out-Null } catch { $threw = $true }
Check 'tag: a non-tree is refused' $threw

# 3. the gate's record: every built image's id, written and read back
$global:ImageIds['marketmind/web:gate-0123456789ab'] = 'sha256:web1'
$global:ImageIds['marketmind/decisions:gate-0123456789ab'] = 'sha256:dec1'
$ids = Get-MmGateImageIds -Services @('web', 'decisions') -Tag 'gate-0123456789ab'
Check 'ids: one per service, in order' ((@($ids.Keys) -join ',') -eq 'web,decisions' -and $ids['decisions'] -eq 'sha256:dec1')
$msg = ''; try { Get-MmGateImageIds -Services @('web', 'trades') -Tag 'gate-0123456789ab' | Out-Null } catch { $msg = $_.Exception.Message }
Check "ids: an image that was not built stops the gate ($msg)" ($msg -match 'trades:gate-0123456789ab was not built')
$root = Join-Path ([IO.Path]::GetTempPath()) ("mm-t1921-" + [guid]::NewGuid().ToString('N'))
try {
    $file = Join-Path $root 'gate-logs\abcd1234\images.txt'
    Write-MmGateImageRecord -Path $file -Tree $tree -Tag 'gate-0123456789ab' -Ids $ids
    $rec = Read-MmGateImageRecord -Path $file
    Check 'record: tree, tag and ids read back' ($rec.Tree -eq $tree -and $rec.Tag -eq 'gate-0123456789ab' -and $rec.Ids['web'] -eq 'sha256:web1' -and $rec.Ids.Count -eq 2)
    Check 'record: none for a commit without one' ($null -eq (Read-MmGateImageRecord -Path (Join-Path $root 'gate-logs\ffff0000\images.txt')))

    # 4. the deploy's check before a reuse: none (no record: as before), match, mismatch (it rebuilds)
    $none = Test-MmGateImageRecord -LocalData $root -Sha8 'ffff0000' -Services @('web')
    Check 'deploy: no gate record = none (the deploy as before)' ($none.State -eq 'none')
    $global:ImageIds['marketmind/web:abcd1234'] = 'sha256:web1'
    $global:ImageIds['marketmind/decisions:abcd1234'] = 'sha256:dec1'
    $m = Test-MmGateImageRecord -LocalData $root -Sha8 'abcd1234' -Services @('web', 'decisions')
    Check 'deploy: the tested images = match (reused)' ($m.State -eq 'match')
    $global:ImageIds['marketmind/decisions:abcd1234'] = 'sha256:other'
    $m = Test-MmGateImageRecord -LocalData $root -Sha8 'abcd1234' -Services @('web', 'decisions')
    Check "deploy: a retagged image = mismatch, named ($($m.Detail))" ($m.State -eq 'mismatch' -and $m.Detail -match 'decisions is sha256:other, the gate tested sha256:dec1')
    $m = Test-MmGateImageRecord -LocalData $root -Sha8 'abcd1234' -Services @('web', 'trades')
    Check 'deploy: a service the gate did not record = mismatch' ($m.State -eq 'mismatch' -and $m.Detail -match 'trades not in')
    $global:ImageIds.Remove('marketmind/web:abcd1234')
    $m = Test-MmGateImageRecord -LocalData $root -Sha8 'abcd1234' -Services @('web')
    Check 'deploy: a missing image = mismatch' ($m.State -eq 'mismatch' -and $m.Detail -match 'web is missing')
} finally { Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue }

# 5. Run-Docker -ImageTag: a full production build only, with a gate tag; refused before any lock, build or docker call
foreach ($case in @(@{ A = @{ Action = 'up'; ImageTag = 'gate-0123456789ab' }; Want = "full '-Action build'" },
                    @{ A = @{ Action = 'build'; Service = @('web'); ImageTag = 'gate-0123456789ab' }; Want = "full '-Action build'" },
                    @{ A = @{ Action = 'build'; ImageTag = 'prod' }; Want = 'gate-<12 hex' })) {
    $a = $case.A
    $msg = ''; try { & (Join-Path $dockerDir 'Run-Docker.ps1') @a | Out-Null } catch { $msg = $_.Exception.Message }
    Check "Run-Docker $(($a.Keys | Sort-Object | ForEach-Object { "-$_ $($a[$_])" }) -join ' '): refused ($msg)" ($msg -match 'T-1921' -and $msg -like "*$($case.Want)*")
}

if ($bad) { Write-Output "FAILED: $bad check(s)"; exit 1 }
Write-Output 'PASSED'
exit 0
