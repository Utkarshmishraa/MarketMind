#Requires -Version 5.1
# T-2442: the one desired-stack record, the one deploy lock and the image pre-flight. docker, powershell.exe (Run-Docker
# and the cleanup) and every deploy step of scripts\mm.ps1 are stubbed: nothing is built, started, stopped or deployed,
# and every file lives in a temporary local-data folder. Fails on the old code: there was no record (the morning start
# took last-good.txt for every service), no lock, no pre-flight before a start, and a deploy into a resting stack started
# one service only and left the resting mark behind.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DesiredStack.ps1
$dockerDir = Split-Path $PSScriptRoot -Parent
$mm = Join-Path $dockerDir '..\..\scripts\mm.ps1'
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("mm-desired-" + [guid]::NewGuid().ToString('N'))
$ld = Join-Path $tmp 'local-data'
$stateDir = Join-Path $tmp 'watchdog'
New-Item -ItemType Directory -Force -Path (Join-Path $ld 'deploy-smoke'), $stateDir | Out-Null

# the deploy script's functions, with every outside effect stubbed (dot-sourced: no command given = its help text only)
$env:MM_EVIDENCE_ONLY_ROOT = $ld
. $mm *> $null
Remove-Item Env:\MM_EVIDENCE_ONLY_ROOT -ErrorAction SilentlyContinue
$prodStateDir = $stateDir
$all = @($KnownServices)
$global:Images = @{}
$global:Deploys = New-Object System.Collections.Generic.List[string]
$global:PsCalls = New-Object System.Collections.Generic.List[string]
$global:Checks = @{}            # sha8 -> post-deploy check exit code (default 0)
$global:PsExit = 0
function docker {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'image' -and $args[1] -eq 'ls') { if ($global:Images.ContainsKey("$($args[3])")) { return 'img-id' }; return }
}
function powershell.exe { $global:PsCalls.Add(($args -join ' ')); $global:LASTEXITCODE = $global:PsExit }
function Deploy([string]$sha, [string]$service, [switch]$Reuse, [string]$HotfixEvidence = '', [switch]$RestartAll) { $global:Deploys.Add("$sha|$service|reuse=$([bool]$Reuse)"); $script:RunDockerExit = 0 }
function WebStamp([string]$sha, [string]$service) { return $sha }
function RunningShaMismatch { return @() }
function PostDeployCheck([string]$sha, [string]$service, [string]$stamp, [bool]$aiWasRunning, [string[]]$Services = @(), [string]$GoodFile = '') { $c = $global:Checks[(Get-MmSha8 $sha)]; if ($null -eq $c) { 0 } else { $c } }
function WatchDecisions { return $null }
function Test-MmAiRunning { return $false }
function AiHostMode { return @{ Mode = 'on-demand'; NewsWriter = 'server' } }
function LatestSmoke { return '' }
function Images([string]$sha8, [string[]]$services) { foreach ($s in $services) { $global:Images["marketmind/${s}:$sha8"] = 'x' } }
function Desired { $d = Read-MmDesiredStack -LocalData $ld; if (-not $d) { return @{} }; $m = @{}; foreach ($k in $d.Services.Keys) { $m[$k] = $d.Services[$k].sha8 }; return $m }
function Reset { Remove-Item -LiteralPath (Join-Path $ld 'deploy-smoke\desired.json'), (Join-Path $ld 'deploy-smoke\last-good.txt') -ErrorAction SilentlyContinue; Remove-Item -LiteralPath (Join-Path $stateDir '*') -ErrorAction SilentlyContinue; $global:Deploys.Clear(); $global:PsCalls.Clear(); $global:Checks = @{}; $global:Images = @{}; $global:PsExit = 0 }
$others = @($all | Where-Object { $_ -ne 'web' })
try {
    # 1. the record itself: one writer, the other services keep their entry, groups per commit
    Reset
    Check 'no record and no last-good.txt: nothing is known' ((Get-MmDesiredMap -LocalData $ld -Services $all).Count -eq 0)
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\last-good.txt') -Value 'aaaa1111' -Encoding ascii
    $m = Get-MmDesiredMap -LocalData $ld -Services $all
    Check 'no record yet: last-good.txt for every service (the first run after T-2442)' ($m.Count -eq $all.Count -and @($m.Values | Select-Object -Unique) -join '' -eq 'aaaa1111')
    Set-MmDesiredStack -LocalData $ld -Services @('web') -Sha8 'bbbb2222cccc' -By 'hotfix' -Why "web fix`tone" -Base $m
    $d = Read-MmDesiredStack -LocalData $ld
    Check 'one service set: web bbbb2222, the others keep last-good aaaa1111' ($d.Services['web'].sha8 -eq 'bbbb2222' -and @($others | Where-Object { $d.Services[$_].sha8 -ne 'aaaa1111' }).Count -eq 0)
    Check 'who, when and why are kept on one line' ($d.Services['web'].by -eq 'hotfix' -and $d.Services['web'].why -eq 'web fix one' -and $d.Services['web'].at)
    $raw = [IO.File]::ReadAllBytes((Get-MmDesiredFile -LocalData $ld))
    Check 'the record is UTF-8 JSON without a BOM (Python reads it)' ($raw[0] -eq [byte][char]'{')
    $g = @(Get-MmDesiredGroups -Map (Get-MmDesiredMap -LocalData $ld -Services $all) -Order $all)
    Check "two commits = two start groups, the bigger first ($(Format-MmDesiredLine -Groups $g))" ($g.Count -eq 2 -and $g[0].Sha8 -eq 'aaaa1111' -and $g[1].Sha8 -eq 'bbbb2222' -and (@($g[1].Services) -join ',') -eq 'web' -and $g[0].Services.Count -eq $others.Count)
    $before = Read-MmDesiredStack -LocalData $ld
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'dddd4444' -By 'deploy/gate' -State deploying
    Set-MmDesiredStack -LocalData $ld -Restore -From $before -Why 'test'
    Check 'restore puts the earlier record back exactly' ((Desired)['web'] -eq 'bbbb2222' -and (Desired)['decisions'] -eq 'aaaa1111')
    Set-MmDesiredStack -LocalData $ld -Restore -From $null
    Check 'restore of "no record" removes the file' (-not (Test-Path -LiteralPath (Get-MmDesiredFile -LocalData $ld)))
    Check 'the collector keeps its own record file (T-2123)' ((Get-MmDesiredFile -LocalData $ld -Record collector) -like '*desired-collector.json')
    # the cleanup keeps every commit the records name (after a rest no container runs)
    Set-MmDesiredStack -LocalData $ld -Services @('decisions') -Sha8 'eeee5555' -By 'rollback'
    Set-MmDesiredStack -LocalData $ld -Record collector -Services @('live-signals') -Sha8 'ffff6666' -By 'collector/gate'
    $keep = @(Get-MmKeepShas -SmokeDir (Join-Path $ld 'deploy-smoke') -Count 3)
    Check "the cleanup keeps the recorded commits ($($keep -join ','))" ($keep -contains 'eeee5555' -and $keep -contains 'ffff6666' -and $keep -contains 'aaaa1111')
    Remove-Item -LiteralPath (Get-MmDesiredFile -LocalData $ld -Record collector)

    # 2. a deploy writes the record; a passed check keeps it
    Reset
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\last-good.txt') -Value 'aaaa1111' -Encoding ascii
    $script:Lane = 'deploy/gate'
    $rc = DeployWithSmoke 'bbbb2222' '' -Reuse
    $d = Read-MmDesiredStack -LocalData $ld
    Check "full deploy passed: every service bbbb2222, by deploy/gate, state running (rc $rc)" ($rc -eq 0 -and @($all | Where-Object { $d.Services[$_].sha8 -ne 'bbbb2222' }).Count -eq 0 -and $d.Services['web'].by -eq 'deploy/gate' -and $d.State -eq 'running')
    $script:Lane = 'hotfix'
    $rc = DeployWithSmoke 'cccc3333' 'web' -HotfixEvidence 'x'
    $d = Desired
    Check 'hotfix of web passed: web cccc3333, the rest stays bbbb2222 (the morning start keeps the hotfix)' ($rc -eq 0 -and $d['web'] -eq 'cccc3333' -and @($others | Where-Object { $d[$_] -ne 'bbbb2222' }).Count -eq 0)

    # 3. a failed full deploy goes back to what was desired before, per commit (never last-good.txt for all)
    $global:Deploys.Clear(); $global:Checks = @{ 'dddd4444' = 1 }
    $script:Lane = 'deploy/gate'
    $rc = DeployWithSmoke 'dddd4444' '' -Reuse
    $d = Desired
    $rb = @($global:Deploys | Select-Object -Skip 1)
    Check "failed deploy: rolled back in two groups ($($rb -join ' / '))" ($rc -eq 1 -and $rb.Count -eq 2 -and $rb[0] -like "bbbb2222|$($others -join ',')|reuse=True" -and $rb[1] -eq 'cccc3333|web|reuse=True')
    Check 'failed deploy: the record names what runs again (web cccc3333, the rest bbbb2222, by auto-rollback)' ($d['web'] -eq 'cccc3333' -and $d['decisions'] -eq 'bbbb2222' -and (Read-MmDesiredStack -LocalData $ld).Services['web'].by -eq 'auto-rollback')
    $global:Deploys.Clear(); $global:Checks = @{ 'eeee5555' = 1 }
    $script:Lane = 'rollback'
    $rc = DeployWithSmoke 'eeee5555' 'decisions' -Reuse
    Check "failed one-service rollback: only decisions back to bbbb2222 ($($global:Deploys -join ' / '))" ($rc -eq 1 -and $global:Deploys[1] -eq 'bbbb2222|decisions|reuse=True' -and (Desired)['decisions'] -eq 'bbbb2222')
    Reset
    $global:Checks = @{ 'aaaa1111' = 1 }
    $rc = DeployWithSmoke 'aaaa1111' '' -Reuse
    Check 'failed first deploy with nothing earlier: no rollback, no record left (the start falls back as before)' ($rc -eq 1 -and $global:Deploys.Count -eq 1 -and -not (Test-Path -LiteralPath (Get-MmDesiredFile -LocalData $ld)))

    # 4. the pre-flight of a start: every image exists, or refused with the list and nothing started
    Reset
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'aaaa1111' -By 'deploy/gate'
    Set-MmDesiredStack -LocalData $ld -Services @('web') -Sha8 'bbbb2222' -By 'hotfix'
    Images 'aaaa1111' $others; Images 'bbbb2222' @('web')
    $want = @($all | Where-Object { $_ -ne 'ai' })   # ai-mode on-demand, AI not running: ai is not started
    $rc = StartDesired
    $calls = @($global:PsCalls)
    Check "start-desired: one Run-Docker up per commit, -NoBuild, never a build ($($calls.Count) calls)" ($rc -eq 0 -and $calls.Count -eq 2 -and @($calls | Where-Object { $_ -match '-Action up' -and $_ -match '-ReuseImages -NoBuild' }).Count -eq 2)
    Check 'start-desired: web from its hotfix commit, the rest from theirs' ($calls[0] -match '-Ref aaaa1111' -and $calls[0] -match "-Service $([regex]::Escape(($want | Where-Object { $_ -ne 'web' }) -join ','))" -and $calls[1] -match '-Ref bbbb2222 .*-Service web')
    $global:PsCalls.Clear(); $global:Images.Remove('marketmind/decisions:aaaa1111')
    $rc = StartDesired
    Check 'start-desired with an image missing: refused (3), nothing started' ($rc -eq 3 -and $global:PsCalls.Count -eq 0)
    $global:PsCalls.Clear(); Images 'aaaa1111' @('decisions', 'web'); Set-MmDesiredStack -LocalData $ld -Services @('web') -Sha8 'aaaa1111' -By 'rollback'
    $rc = StartDesired
    Check 'one commit for every service: one full up (no -Service), as before' ($rc -eq 0 -and $global:PsCalls.Count -eq 1 -and $global:PsCalls[0] -notmatch '-Service')

    # 5. a deploy while the stack rests: it says so, starts the rest from the record, leaves consistent markers
    Reset
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'aaaa1111' -By 'deploy/gate'
    Images 'aaaa1111' $all
    Set-Content -LiteralPath (Join-Path $stateDir 'resting') -Value '{"session": "2026-10-30", "since": "2026-10-30T12:40:00+00:00", "by": "mm rest"}' -Encoding ascii
    $script:Lane = 'hotfix'
    $out = (DeployWithSmoke 'bbbb2222' 'web' -HotfixEvidence 'x' 6>&1 | Out-String)
    Check 'deploy into a resting stack: says so' ($out -match 'RESTING for the night')
    Check "deploy into a resting stack: the rest of the stack started from the record first ($($global:PsCalls[0]))" ($global:PsCalls.Count -ge 1 -and $global:PsCalls[0] -match '-Ref aaaa1111' -and $global:PsCalls[0] -notmatch '(,|-Service )web(,| |$)' -and $global:Deploys[0] -eq 'bbbb2222|web|reuse=False')
    $awake = Get-Content -LiteralPath (Join-Path $stateDir 'awake') -Raw | ConvertFrom-Json
    Check 'deploy into a resting stack: resting mark cleared, awake for that session, one rest-log row' (-not (Test-Path -LiteralPath (Join-Path $stateDir 'resting')) -and $awake.session -eq '2026-10-30' -and (Get-Content -LiteralPath (Join-Path $stateDir 'rest-log.jsonl') -Raw) -match 'deploy_woke')
    Check 'deploy into a resting stack: the record names the new web' ((Desired)['web'] -eq 'bbbb2222')
    Reset
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'aaaa1111' -By 'deploy/gate'
    Images 'aaaa1111' @('web')   # every other image of aaaa1111 is gone
    Set-Content -LiteralPath (Join-Path $stateDir 'resting') -Value '{"session": "2026-10-30"}' -Encoding ascii
    $rc = DeployWithSmoke 'bbbb2222' 'web' -HotfixEvidence 'x' *> $null
    $rc = $global:Deploys.Count
    Check 'resting stack, an image of the rest missing: the pre-flight refuses, nothing deployed or started, record unchanged' ($rc -eq 0 -and $global:PsCalls.Count -eq 0 -and (Desired)['web'] -eq 'aaaa1111' -and (Test-Path -LiteralPath (Join-Path $stateDir 'resting')))

    # 6. the one deploy lock: a second deploy, rollback, hotfix or start is refused while one runs, naming it
    Reset
    $lockFile = (Resolve-Path (Join-Path $dockerDir 'DesiredStack.ps1')).Path
    $ready = Join-Path $tmp 'holder.ready'
    $holder = Start-Process powershell -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command',
        ". '$lockFile'; `$l = Enter-MmDeployLock -LocalData '$ld' -Action 'deploy' -Sha 'aaaa1111'; Set-Content -LiteralPath '$ready' -Value ok; Start-Sleep -Seconds 60")
    try {
        $deadline = (Get-Date).AddSeconds(20)
        while (-not (Test-Path -LiteralPath $ready) -and (Get-Date) -lt $deadline -and -not $holder.HasExited) { Start-Sleep -Milliseconds 100 }
        $msg = ''
        try { $null = Enter-MmDeployLock -LocalData $ld -Action 'rollback' -Sha 'bbbb2222' } catch { $msg = $_.Exception.Message }
        Check "a second caller is refused, naming the holder ($msg)" ($msg -like 'T-2442: another deploy is running (deploy aaaa1111 (process*' -and $msg -like "*'rollback' was not started*")
        Check 'the holder is readable while it holds the lock' ((Get-MmDeployLockHolder -LocalData $ld) -like 'deploy aaaa1111*')
        $realPs = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'   # not the stub above
        $head = ((& git -C (Join-Path $dockerDir '..\..') rev-parse HEAD) | Out-String).Trim()
        foreach ($cmd in @(@('deploy', $head), @('rollback', $head, 'web'), @('start-desired'), @('deploy', 'collector', $head))) {
            $env:MM_EVIDENCE_ONLY_ROOT = $ld
            try { $o = (& $realPs -NoProfile -ExecutionPolicy Bypass -File $mm @cmd 2>&1 | Out-String); $code = $LASTEXITCODE }
            finally { Remove-Item Env:\MM_EVIDENCE_ONLY_ROOT -ErrorAction SilentlyContinue }
            Check "mm $($cmd[0]) $(if ($cmd.Count -gt 1 -and $cmd[1] -eq 'collector') { 'collector ' })while a deploy holds the lock: exit 2, refused before anything" ($code -eq 2 -and $o -match 'T-2442: another deploy is running' -and $o -notmatch 'evidence OK')
        }
    } finally {
        if (-not $holder.HasExited) { $holder.Kill() }
        $holder.WaitForExit()
    }
    Check 'a holder that died leaves no lock (its handle closed with it)' ((Get-MmDeployLockHolder -LocalData $ld) -eq '')
    $l = Enter-MmDeployLock -LocalData $ld -Action 'deploy' -Sha 'cccc3333'
    Check 'the next caller takes the lock' ($null -ne $l)
    $l.Dispose()
    Check 'a released lock is free again' ((Get-MmDeployLockHolder -LocalData $ld) -eq '')

    # 7. Run-Docker -NoBuild (the start) refuses a missing image in its dry run with the list; the pre-flight sits
    # before the compose up that recreates containers
    $rd = Join-Path $dockerDir 'Run-Docker.ps1'
    $global:Images = @{}
    $dry = "$(& $rd -Action up -Ref HEAD -ReuseImages -NoBuild -Service web -DryRun 6>&1 *>&1)"
    Check "Run-Docker -NoBuild dry run with the image missing: REFUSED with the list ($($dry.Trim()))" ($dry -match 'REFUSED: -NoBuild and missing marketmind/web:[0-9a-f]{8}')
    $dry = "$(& $rd -Action up -Ref HEAD -Service 'web,decisions' -DryRun 6>&1 *>&1)"
    Check "Run-Docker takes 'a,b' as two services ($($dry.Trim()))" ($dry -match '\(web, decisions\): BUILD \(missing: marketmind/web:[0-9a-f]{8}, marketmind/decisions:[0-9a-f]{8}\)')
    $src = Get-Content -Raw -LiteralPath $rd
    $up = $src.Substring($src.IndexOf("'up' {"))
    Check 'Run-Docker: the -NoBuild refusal and the image pre-flight come before the compose up' ($up.IndexOf('T-2442: -NoBuild') -gt 0 -and $up.IndexOf('T-2442: image pre-flight') -gt $up.IndexOf('T-2442: -NoBuild') -and $up.IndexOf("@('up', '--detach', '--no-build', '--no-deps')") -gt $up.IndexOf('T-2442: image pre-flight'))
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Output "desired stack: $bad case(s) wrong"; exit 1 }
Write-Output 'desired stack: PASSED'
