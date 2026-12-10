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
    if ($args[0] -eq 'ps') { if ($global:StackUp) { return 'cid' }; return }
}
$global:StackUp = $false
$global:Interrupt = ''   # a commit whose Deploy is cut off (Ctrl+C, a closed window, a reboot)
function powershell.exe { $global:PsCalls.Add(($args -join ' ')); $global:LASTEXITCODE = $global:PsExit }
function Deploy([string]$sha, [string]$service, [switch]$Reuse, [switch]$RestartAll) { $global:Deploys.Add("$sha|$service|reuse=$([bool]$Reuse)"); if ($global:Interrupt -and $sha -eq $global:Interrupt) { throw 'interrupted' }; $script:RunDockerExit = 0 }
function WebStamp([string]$sha, [string]$service) { return $sha }
function RunningShaMismatch { return @() }
function PostDeployCheck([string]$sha, [string]$service, [string]$stamp, [bool]$aiWasRunning, [string[]]$Services = @(), [string]$GoodFile = $lastGood) {
    # like the real one: a pass makes this commit last-good.txt
    $c = $global:Checks[(Get-MmSha8 $sha)]; if ($null -eq $c) { $c = 0 }
    if ($c -eq 0) { Set-Content -LiteralPath $GoodFile -Value (Get-MmSha8 $sha) -Encoding ascii }
    $c
}
function WatchDecisions { return $null }
function Test-MmAiRunning { return $false }
function MarketHours { return $false }   # T-3802: these deploys run off-market (the in-session rollback is Test-DeployNotStarted.ps1)
function AiHostMode { return @{ Mode = 'on-demand' } }
function LatestSmoke { return '' }
function Images([string]$sha8, [string[]]$services) { foreach ($s in $services) { $global:Images["marketmind/${s}:$sha8"] = 'x' } }
function Desired { $d = Read-MmDesiredStack -LocalData $ld; if (-not $d) { return @{} }; $m = @{}; foreach ($k in $d.Services.Keys) { $m[$k] = $d.Services[$k].sha8 }; return $m }
function Reset { Remove-Item -LiteralPath (Join-Path $ld 'deploy-smoke\desired.json'), (Join-Path $ld 'deploy-smoke\last-good.txt') -ErrorAction SilentlyContinue; Remove-Item -LiteralPath (Join-Path $stateDir '*') -ErrorAction SilentlyContinue; $global:Deploys.Clear(); $global:PsCalls.Clear(); $global:Checks = @{}; $global:Images = @{}; $global:PsExit = 0 }
$others = @($all | Where-Object { $_ -ne 'web' })
try {
    # 1. the record itself: one writer, the other services keep their entry, groups per commit
    Reset
    Check 'no record and no last-good.txt: nothing is known' ((Get-MmDesiredMap -LocalData $ld -Services $all).Count -eq 0)
    # T-4338: no record and no last-good.txt, but a passed commit in good-history.txt: a Docker restart recovers that stack
    $hist = Join-Path $ld 'deploy-smoke\good-history.txt'
    Set-Content -LiteralPath $hist -Value @('bbbb2222', 'cccc3333') -Encoding ascii
    $m = Get-MmDesiredMap -LocalData $ld -Services $all
    Check 'no record, no last-good.txt: the newest good-history.txt commit for every service' ($m.Count -eq $all.Count -and @($m.Values | Select-Object -Unique) -join '' -eq 'bbbb2222')
    Check 'the collector record never borrows the app good-history' ((Get-MmDesiredMap -LocalData $ld -Services $all -Record collector).Count -eq 0)
    Remove-Item -LiteralPath $hist -Force
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\last-good.txt') -Value 'aaaa1111' -Encoding ascii
    $m = Get-MmDesiredMap -LocalData $ld -Services $all
    Check 'no record yet: last-good.txt for every service (the first run after T-2442)' ($m.Count -eq $all.Count -and @($m.Values | Select-Object -Unique) -join '' -eq 'aaaa1111')
    Set-MmDesiredStack -LocalData $ld -Services @('web') -Sha8 'bbbb2222cccc' -By 'deploy-in-session' -Why "web fix`tone" -Base $m
    $d = Read-MmDesiredStack -LocalData $ld
    Check 'one service set: web bbbb2222, the others keep last-good aaaa1111' ($d.Services['web'].sha8 -eq 'bbbb2222' -and @($others | Where-Object { $d.Services[$_].sha8 -ne 'aaaa1111' }).Count -eq 0)
    Check 'who, when and why are kept on one line' ($d.Services['web'].by -eq 'deploy-in-session' -and $d.Services['web'].why -eq 'web fix one' -and $d.Services['web'].at)
    $raw = [IO.File]::ReadAllBytes((Get-MmDesiredFile -LocalData $ld))
    Check 'the record is UTF-8 JSON without a BOM (Python reads it)' ($raw[0] -eq [byte][char]'{')
    $g = @(Get-MmDesiredGroups -Map (Get-MmDesiredMap -LocalData $ld -Services $all) -Order $all)
    Check "two commits = two start groups, the bigger first ($(Format-MmDesiredLine -Groups $g))" ($g.Count -eq 2 -and $g[0].Sha8 -eq 'aaaa1111' -and $g[1].Sha8 -eq 'bbbb2222' -and (@($g[1].Services) -join ',') -eq 'web' -and $g[0].Services.Count -eq $others.Count)
    $before = Read-MmDesiredStack -LocalData $ld
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'dddd4444' -By 'deploy/gate' -State deploying
    Set-MmDesiredStack -LocalData $ld -Restore -From $before -Why 'test'
    Check 'restore puts the earlier record back exactly' ((Desired)['web'] -eq 'bbbb2222' -and (Desired)['ideas'] -eq 'aaaa1111')
    Set-MmDesiredStack -LocalData $ld -Restore -From $null
    Check 'restore of "no record" removes the file' (-not (Test-Path -LiteralPath (Get-MmDesiredFile -LocalData $ld)))
    Check 'the collector keeps its own record file (T-2123)' ((Get-MmDesiredFile -LocalData $ld -Record collector) -like '*desired-collector.json')
    # T-2587: a record written before the T-2508 rename still names decisions / server; the next write drops them
    $old = [ordered]@{ record = 'app'; state = 'running'; services = [ordered]@{
        decisions = @{ sha8 = '0ad0ad00'; prev = ''; by = 'deploy/gate'; at = ''; why = 'before the rename' }
        server = @{ sha8 = '0ad0ad00'; prev = ''; by = 'deploy/gate'; at = ''; why = 'before the rename' }
        ideas = @{ sha8 = 'aaaa1111'; prev = ''; by = 'deploy/gate'; at = ''; why = 'test' } } }
    [IO.File]::WriteAllText((Get-MmDesiredFile -LocalData $ld), ($old | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
    $retired = Read-MmDesiredStack -LocalData $ld
    Set-MmDesiredStack -LocalData $ld -Services @('web') -Sha8 'bbbb2222' -By 'deploy-in-session'
    $d = Read-MmDesiredStack -LocalData $ld
    Check 'T-2587: a write keeps only services.json names (decisions / server dropped)' (-not $d.Services.ContainsKey('decisions') -and -not $d.Services.ContainsKey('server') -and $d.Services['ideas'].sha8 -eq 'aaaa1111' -and $d.Services['web'].sha8 -eq 'bbbb2222')
    Set-MmDesiredStack -LocalData $ld -Restore -From $retired -Why 'test'
    $d = Read-MmDesiredStack -LocalData $ld
    Check 'T-2587: a restore drops retired names too' (-not $d.Services.ContainsKey('decisions') -and $d.Services['ideas'].sha8 -eq 'aaaa1111')
    $threw = $false; try { Set-MmDesiredStack -LocalData $ld -Services @('server') -Sha8 'bbbb2222' -By 'test' } catch { $threw = "$_" -like 'T-2587:*' }
    Check 'T-2587: a service outside services.json is refused, never recorded' $threw
    Remove-Item -LiteralPath (Get-MmDesiredFile -LocalData $ld)   # back to "no record" for the cases below
    # the cleanup keeps every commit the records name (after a rest no container runs)
    Set-MmDesiredStack -LocalData $ld -Services @('ideas') -Sha8 'eeee5555' -By 'rollback'
    Set-MmDesiredStack -LocalData $ld -Record collector -Services @('collector') -Sha8 'ffff6666' -By 'collector/gate'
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
    $script:Lane = 'deploy-in-session/gate'
    $rc = DeployWithSmoke 'cccc3333' 'web'
    $d = Desired
    Check 'a deploy of web passed: web cccc3333, the rest stays bbbb2222 (the morning start keeps it)' ($rc -eq 0 -and $d['web'] -eq 'cccc3333' -and @($others | Where-Object { $d[$_] -ne 'bbbb2222' }).Count -eq 0)

    # 3. a failed full deploy goes back to what was desired before, per commit (never last-good.txt for all)
    $global:Deploys.Clear(); $global:Checks = @{ 'dddd4444' = 1 }
    $script:Lane = 'deploy/gate'
    $rc = DeployWithSmoke 'dddd4444' '' -Reuse
    $d = Desired
    $rb = @($global:Deploys | Select-Object -Skip 1)
    Check "failed deploy: rolled back in two groups ($($rb -join ' / '))" ($rc -eq 1 -and $rb.Count -eq 2 -and $rb[0] -like "bbbb2222|$($others -join ',')|reuse=True" -and $rb[1] -eq 'cccc3333|web|reuse=True')
    Check 'failed deploy: the record names what runs again (web cccc3333, the rest bbbb2222, by auto-rollback)' ($d['web'] -eq 'cccc3333' -and $d['ideas'] -eq 'bbbb2222' -and (Read-MmDesiredStack -LocalData $ld).Services['web'].by -eq 'auto-rollback')
    $lg = (Get-Content -LiteralPath $lastGood -TotalCount 1).Trim()
    Check "two-group rollback: last-good.txt ends on the main group's commit, not the smaller one's ($lg)" ($lg -eq 'bbbb2222')
    Check 'after a rollback the record is settled (running, no prev left)' ((Read-MmDesiredStack -LocalData $ld).State -eq 'running' -and -not (Read-MmDesiredStack -LocalData $ld).Services['web'].prev)

    # 3b. review HIGH 2: an interrupted deploy (Ctrl+C, a closed window, a reboot) leaves the start on the commit before it
    $global:Deploys.Clear(); $global:Interrupt = 'ffff6666'
    $script:Lane = 'deploy/gate'
    try { $null = DeployWithSmoke 'ffff6666' '' -Reuse *> $null } catch { }
    $global:Interrupt = ''
    $rec = Read-MmDesiredStack -LocalData $ld
    Check "interrupted deploy: the record says deploying ffff6666 with each service's commit before it (state $($rec.State))" ($rec.State -eq 'deploying' -and $rec.Services['ideas'].sha8 -eq 'ffff6666' -and $rec.Services['ideas'].prev -eq 'bbbb2222' -and $rec.Services['web'].prev -eq 'cccc3333')
    $m = Get-MmDesiredMap -LocalData $ld -Services $all
    Check 'interrupted deploy: every reader answers the commit before it, never the unverified one' ($m['ideas'] -eq 'bbbb2222' -and $m['web'] -eq 'cccc3333')
    $global:PsCalls.Clear(); Images 'bbbb2222' $others; Images 'cccc3333' @('web')
    $rc = StartDesired
    Check "interrupted deploy: the start runs bbbb2222 + web cccc3333, never ffff6666 ($rc)" ($rc -eq 0 -and @($global:PsCalls | Where-Object { $_ -match 'ffff6666' }).Count -eq 0 -and $global:PsCalls[0] -match '-Ref bbbb2222' -and $global:PsCalls[1] -match '-Ref cccc3333')
    $global:Deploys.Clear(); $global:Checks = @{ '11112222' = 1 }
    $rc = DeployWithSmoke '11112222' 'ideas' -Reuse
    Check "the next deploy after an interrupted one rolls back to the commit before it, not ffff6666 ($($global:Deploys -join ' / '))" ($rc -eq 1 -and $global:Deploys[1] -eq 'bbbb2222|ideas|reuse=True' -and (Get-MmDesiredMap -LocalData $ld -Services $all)['ideas'] -eq 'bbbb2222')
    Check 'that write settles the record (running): every service its effective commit' ((Read-MmDesiredStack -LocalData $ld).State -eq 'running' -and (Desired)['jobs'] -eq 'bbbb2222' -and (Desired)['web'] -eq 'cccc3333')

    # 3c. review LOW d: a service the record does not name comes from last-good.txt, never silently skipped
    Set-MmDesiredStack -LocalData $ld -Restore -From $null
    Set-MmDesiredStack -LocalData $ld -Services @('web') -Sha8 'bbbb2222' -By 'deploy-in-session'
    Set-Content -LiteralPath $lastGood -Value 'aaaa1111' -Encoding ascii
    $m = Get-MmDesiredMap -LocalData $ld -Services $all
    Check 'a service missing from the record: last-good.txt for it' ($m['web'] -eq 'bbbb2222' -and $m.Count -eq $all.Count -and $m['ideas'] -eq 'aaaa1111')
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'bbbb2222' -By 'deploy/gate'   # back to one commit for the next case
    $global:Deploys.Clear(); $global:Checks = @{ 'eeee5555' = 1 }
    $script:Lane = 'rollback'
    $rc = DeployWithSmoke 'eeee5555' 'ideas' -Reuse
    Check "failed one-service rollback: only ideas back to bbbb2222 ($($global:Deploys -join ' / '))" ($rc -eq 1 -and $global:Deploys[1] -eq 'bbbb2222|ideas|reuse=True' -and (Desired)['ideas'] -eq 'bbbb2222')
    Reset
    $global:Checks = @{ 'aaaa1111' = 1 }
    $rc = DeployWithSmoke 'aaaa1111' '' -Reuse
    Check 'failed first deploy with nothing earlier: no rollback, no record left (the start falls back as before)' ($rc -eq 1 -and $global:Deploys.Count -eq 1 -and -not (Test-Path -LiteralPath (Get-MmDesiredFile -LocalData $ld)))

    # 4. the pre-flight of a start: every image exists, or refused with the list and nothing started
    Reset
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'aaaa1111' -By 'deploy/gate'
    Set-MmDesiredStack -LocalData $ld -Services @('web') -Sha8 'bbbb2222' -By 'deploy-in-session'
    Images 'aaaa1111' $others; Images 'bbbb2222' @('web')
    $want = @($all | Where-Object { $_ -ne 'ai' })   # ai-mode on-demand, AI not running: ai is not started
    $rc = StartDesired
    $calls = @($global:PsCalls)
    Check "start-desired: one Run-Docker up per commit, -NoBuild, never a build ($($calls.Count) calls)" ($rc -eq 0 -and $calls.Count -eq 2 -and @($calls | Where-Object { $_ -match '-Action up' -and $_ -match '-ReuseImages -NoBuild' }).Count -eq 2)
    Check 'start-desired: web from its own commit, the rest from theirs' ($calls[0] -match '-Ref aaaa1111' -and $calls[0] -match "-Service $([regex]::Escape(($want | Where-Object { $_ -ne 'web' }) -join ','))" -and $calls[1] -match '-Ref bbbb2222 .*-Service web')
    $global:PsCalls.Clear(); $global:Images.Remove('marketmind/ideas:aaaa1111')
    $rc = StartDesired
    Check 'start-desired with an image missing: refused (3), nothing started' ($rc -eq 3 -and $global:PsCalls.Count -eq 0)
    $global:PsCalls.Clear(); Images 'aaaa1111' @('ideas', 'web'); Set-MmDesiredStack -LocalData $ld -Services @('web') -Sha8 'aaaa1111' -By 'rollback'
    $rc = StartDesired
    Check 'one commit for every service: one full up (no -Service), as before' ($rc -eq 0 -and $global:PsCalls.Count -eq 1 -and $global:PsCalls[0] -notmatch '-Service')

    # 5. a deploy while the stack rests: it says so, starts the rest from the record, leaves consistent markers
    Reset
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'aaaa1111' -By 'deploy/gate'
    Images 'aaaa1111' $all
    Set-Content -LiteralPath (Join-Path $stateDir 'resting') -Value '{"session": "2026-10-30", "since": "2026-10-30T12:40:00+00:00", "by": "mm rest"}' -Encoding ascii
    $script:Lane = 'deploy-in-session/gate'
    $out = (DeployWithSmoke 'bbbb2222' 'web' 6>&1 | Out-String)
    Check 'deploy into a resting stack: says so' ($out -match 'RESTING for the night')
    Check "deploy into a resting stack: the rest of the stack started from the record first ($($global:PsCalls[0]))" ($global:PsCalls.Count -ge 1 -and $global:PsCalls[0] -match '-Ref aaaa1111' -and $global:PsCalls[0] -notmatch '(,|-Service )web(,| |$)' -and $global:Deploys[0] -eq 'bbbb2222|web|reuse=False')
    $awake = Get-Content -LiteralPath (Join-Path $stateDir 'awake') -Raw | ConvertFrom-Json
    Check 'deploy into a resting stack: resting mark cleared, awake for that session, one rest-log row' (-not (Test-Path -LiteralPath (Join-Path $stateDir 'resting')) -and $awake.session -eq '2026-10-30' -and (Get-Content -LiteralPath (Join-Path $stateDir 'rest-log.jsonl') -Raw) -match 'deploy_woke')
    Check 'deploy into a resting stack: the record names the new web' ((Desired)['web'] -eq 'bbbb2222')
    Reset
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'aaaa1111' -By 'deploy/gate'
    Images 'aaaa1111' @('web')   # every other image of aaaa1111 is gone
    Set-Content -LiteralPath (Join-Path $stateDir 'resting') -Value '{"session": "2026-10-30"}' -Encoding ascii
    $rc = DeployWithSmoke 'bbbb2222' 'web' *> $null
    $rc = $global:Deploys.Count
    Check 'resting stack, an image of the rest missing: the pre-flight refuses, nothing deployed or started, record unchanged' ($rc -eq 0 -and $global:PsCalls.Count -eq 0 -and (Desired)['web'] -eq 'aaaa1111' -and (Test-Path -LiteralPath (Join-Path $stateDir 'resting')))

    # 5b. review LOW c: start-desired by hand in the session hold while the app stack runs is refused; the morning start
    # (-FromStart) and a stopped stack go on (here to the pre-flight: no image, exit 3). In-process, docker stubbed.
    Reset
    Set-MmDesiredStack -LocalData $ld -Services $all -Sha8 'aaaa1111' -By 'deploy/gate'
    $env:MM_EVIDENCE_ONLY_ROOT = $ld; $env:MM_TEST_CLOCK = '1'; $env:MM_NOW = '2026-10-21T10:00:00+05:30'
    try {
        $global:StackUp = $true
        $o = (& $mm start-desired 6>&1 *>&1 | Out-String); $c1 = $LASTEXITCODE
        $o2 = (& $mm start-desired -FromStart 6>&1 *>&1 | Out-String); $c2 = $LASTEXITCODE
        $global:StackUp = $false
        $o3 = (& $mm start-desired 6>&1 *>&1 | Out-String); $c3 = $LASTEXITCODE
    } finally { Remove-Item Env:\MM_EVIDENCE_ONLY_ROOT, Env:\MM_TEST_CLOCK, Env:\MM_NOW -ErrorAction SilentlyContinue; $global:StackUp = $false }
    Check "start-desired by hand in session with the stack up: refused, exit 2 ($c1)" ($c1 -eq 2 -and $o -match 'refused: the app stack is running and the session hold lasts')
    Check "start-desired -FromStart (the morning start) in session: past the freeze rule ($c2)" ($c2 -eq 3 -and $o2 -match 'image pre-flight')
    Check "start-desired by hand in session with the stack down: past the freeze rule ($c3)" ($c3 -eq 3 -and $o3 -match 'image pre-flight')
    # review HIGH 1: mm.ps1 run inside an open console (the same process lives on) releases its lock when the verb ends
    Check 'an in-process start-desired released the lock' ((Get-MmDeployLockHolder -LocalData $ld) -eq '')
    $env:MM_EVIDENCE_ONLY_ROOT = $ld
    try { $null = (& $mm deploy (((& git -C (Join-Path $dockerDir '..\..') rev-parse HEAD) | Out-String).Trim()) ideas -NoGate 'test: in-process' *>&1 | Out-String); $c4 = $LASTEXITCODE }
    finally { Remove-Item Env:\MM_EVIDENCE_ONLY_ROOT -ErrorAction SilentlyContinue }
    $free = $false; try { $p = [IO.File]::Open((Get-MmDeployLockFile -LocalData $ld), 'Open', 'ReadWrite', 'Read'); $p.Dispose(); $free = $true } catch { }
    Check "an in-process mm deploy (exit $c4) released the lock: this console can take it again" ($c4 -eq 0 -and $free)

    # 6. the one deploy lock: a second deploy, rollback or start is refused while one runs, naming it
    Reset
    # T-3267: the watchdog's side of the same lock, on the host's Windows Python (rest_cycle.py: the rest takes it, the
    # watchdog reads it), the interpreter mm.ps1 and the watchdog task use (.venv-win, else python on PATH)
    $winPy = Join-Path $dockerDir '..\..\.venv-win\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $winPy)) { $winPy = (Get-Command python -ErrorAction SilentlyContinue).Source }
    Check "the host's Windows Python is found ($winPy)" ([bool]$winPy)
    $smokeDir = Join-Path $ld 'deploy-smoke'
    $probe = Join-Path $tmp 'lock_probe.py'
    Set-Content -LiteralPath $probe -Encoding ascii -Value @'
import importlib.util, json, sys, time
from pathlib import Path
spec = importlib.util.spec_from_file_location("rest_cycle_t3267", sys.argv[1])
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)
smoke = Path(sys.argv[2])
if sys.argv[3] == "hold":
    lock = rc.acquire_deploy_lock(smoke, "rest", "2026-10-30")
    Path(sys.argv[4]).write_text("ok", encoding="ascii")
    time.sleep(60)
else:
    out = {"holder": rc.deploy_lock(smoke), "stale": rc.deploy_lock_state(smoke)["stale"], "busy": "", "took": False}
    try:
        rc.acquire_deploy_lock(smoke, "rest", "2026-10-30", wait_s=1).close()
        out["took"] = True
    except rc.DeployLockBusy as busy:
        out["busy"] = str(busy)
    print(json.dumps(out))
'@
    $restCycle = Join-Path $dockerDir 'rest_cycle.py'
    function Read-PyLock {
        if (-not $winPy) { return [pscustomobject]@{ holder = 'no Windows Python'; stale = $null; busy = ''; took = $false } }
        $o = (& $winPy $probe $restCycle $smokeDir 'read' 2>&1 | Out-String)
        try { return ($o | ConvertFrom-Json) } catch { return [pscustomobject]@{ holder = "unreadable: $o"; stale = $null; busy = ''; took = $false } }
    }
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
        $py = Read-PyLock
        Check "the watchdog's Python sees the PowerShell deploy's lock, alive ($($py.holder))" ("$($py.holder)" -like 'deploy aaaa1111 (process *' -and $py.stale -eq $false)
        Check "the rest's Python lock is refused while that deploy holds it ($($py.busy))" ("$($py.busy)" -like 'deploy aaaa1111*' -and -not $py.took)
        $realPs = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'   # not the stub above
        $head = ((& git -C (Join-Path $dockerDir '..\..') rev-parse HEAD) | Out-String).Trim()
        foreach ($cmd in @(@('deploy', $head), @('rollback', $head, 'web'), @('start-desired'), @('deploy', 'collector', $head))) {
            # a fixed clock off-market (a Saturday): the lock is what refuses here, whatever time the test runs at
            $env:MM_EVIDENCE_ONLY_ROOT = $ld; $env:MM_TEST_CLOCK = '1'; $env:MM_NOW = '2026-10-24T10:00:00+05:30'
            try { $o = (& $realPs -NoProfile -ExecutionPolicy Bypass -File $mm @cmd 2>&1 | Out-String); $code = $LASTEXITCODE }
            finally { Remove-Item Env:\MM_EVIDENCE_ONLY_ROOT, Env:\MM_TEST_CLOCK, Env:\MM_NOW -ErrorAction SilentlyContinue }
            Check "mm $($cmd[0]) $(if ($cmd.Count -gt 1 -and $cmd[1] -eq 'collector') { 'collector ' })while a deploy holds the lock: exit 2, refused before anything" ($code -eq 2 -and $o -match 'T-2442: another deploy is running' -and $o -notmatch 'evidence OK')
        }
    } finally {
        if (-not $holder.HasExited) { $holder.Kill() }
        $holder.WaitForExit()
    }
    Check 'a holder that died leaves no lock (its handle closed with it)' ((Get-MmDeployLockHolder -LocalData $ld) -eq '')
    $py = Read-PyLock
    Check "the watchdog's Python sees no lock either, and the rest takes it ($($py.holder)$($py.busy))" ("$($py.holder)" -eq '' -and $py.took)
    # the rest holding the lock (Python) refuses a PowerShell deploy, naming the rest
    $pyReady = Join-Path $tmp 'py-holder.ready'
    $pyHolder = $null
    if ($winPy) { $pyHolder = Start-Process $winPy -PassThru -WindowStyle Hidden -ArgumentList @("`"$probe`"", "`"$restCycle`"", "`"$smokeDir`"", 'hold', "`"$pyReady`"") }
    try {
        $deadline = (Get-Date).AddSeconds(30)
        while ($pyHolder -and -not (Test-Path -LiteralPath $pyReady) -and (Get-Date) -lt $deadline -and -not $pyHolder.HasExited) { Start-Sleep -Milliseconds 100 }
        $msg = ''
        try { $l = Enter-MmDeployLock -LocalData $ld -Action 'deploy' -Sha 'eeee5555' -WaitSeconds 1; $l.Dispose(); $msg = 'TOOK' } catch { $msg = $_.Exception.Message }
        Check "a PowerShell deploy is refused while the rest's Python holds the lock ($msg)" ($msg -like 'T-2442: another deploy is running (rest 2026-10-30*')
    } finally { if ($pyHolder) { if (-not $pyHolder.HasExited) { $pyHolder.Kill() }; $pyHolder.WaitForExit() } }
    $l = Enter-MmDeployLock -LocalData $ld -Action 'deploy' -Sha 'cccc3333'
    Check 'the next caller takes the lock' ($null -ne $l)
    $l.Dispose()
    Check 'a released lock is free again' ((Get-MmDeployLockHolder -LocalData $ld) -eq '')
    # review MEDIUM c: a reader's probe (the watchdog opens the file for a moment every minute) never refuses a deploy
    $prober = Start-Process powershell -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command',
        "`$p = '$(Get-MmDeployLockFile -LocalData $ld)'; `$end = (Get-Date).AddSeconds(20); while ((Get-Date) -lt `$end) { try { `$f = [IO.File]::Open(`$p, 'OpenOrCreate', 'ReadWrite', 'ReadWrite'); Start-Sleep -Milliseconds 200; `$f.Dispose() } catch { }; Start-Sleep -Milliseconds 200 }")
    try {
        Start-Sleep -Seconds 2
        $msg = ''; $l = $null
        try { $l = Enter-MmDeployLock -LocalData $ld -Action 'deploy' -Sha 'dddd4444' } catch { $msg = $_.Exception.Message }
        Check "a probe opening the lock file for 0.2 s every 0.4 s: the deploy still gets the lock ($msg)" ($null -ne $l -and -not $msg)
        if ($l) { $l.Dispose() }
    } finally { if (-not $prober.HasExited) { $prober.Kill() }; $prober.WaitForExit() }

    # 7. Run-Docker -NoBuild (the start) refuses a missing image in its dry run with the list; the pre-flight sits
    # before the compose up that recreates containers
    $rd = Join-Path $dockerDir 'Run-Docker.ps1'
    $global:Images = @{}
    $dry = "$(& $rd -Action up -Ref HEAD -ReuseImages -NoBuild -Service web -DryRun 6>&1 *>&1)"
    Check "Run-Docker -NoBuild dry run with the image missing: REFUSED with the list ($($dry.Trim()))" ($dry -match 'REFUSED: -NoBuild and missing marketmind/web:[0-9a-f]{8}')
    $dry = "$(& $rd -Action up -Ref HEAD -Service 'web,ideas' -DryRun 6>&1 *>&1)"
    Check "Run-Docker takes 'a,b' as two services ($($dry.Trim()))" ($dry -match '\(web, ideas\): BUILD \(missing: marketmind/web:[0-9a-f]{8}, marketmind/ideas:[0-9a-f]{8}\)')
    $src = Get-Content -Raw -LiteralPath $rd
    $up = $src.Substring($src.IndexOf("'up' {"))
    Check 'Run-Docker: the -NoBuild refusal and the image pre-flight come before the compose up' ($up.IndexOf('T-2442: -NoBuild') -gt 0 -and $up.IndexOf('T-2442: image pre-flight') -gt $up.IndexOf('T-2442: -NoBuild') -and $up.IndexOf('Get-MmUpArgs') -gt $up.IndexOf('T-2442: image pre-flight'))   # T-2508: the up words are Get-MmUpArgs
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Output "desired stack: $bad case(s) wrong"; exit 1 }
Write-Output 'desired stack: PASSED'
