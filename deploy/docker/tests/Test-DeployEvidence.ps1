#Requires -Version 5.1
# T-1487 / T-1488: the deploy evidence rules (DeployEvidence.ps1) on fixture folders. Nothing is built or deployed:
# the functions only read files under a temporary local-data folder.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DeployEvidence.ps1
$dockerDir = Split-Path $PSScriptRoot -Parent
. (Join-Path $dockerDir 'DeployEvidence.ps1')
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }
$ld = Join-Path ([IO.Path]::GetTempPath()) ("mm-evidence-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path (Join-Path $ld 'deploy-smoke\hotfix') | Out-Null
$sha = 'fee655e6' + ('a' * 32)       # the 23 Oct commit that went live in session without a gate log
$other = 'bbbbbbbb' + ('c' * 32)
function HotfixFolder([string]$name, [string]$line) {
    $f = Join-Path $ld "deploy-smoke\hotfix\$name"
    New-Item -ItemType Directory -Force -Path $f | Out-Null
    Set-Content -LiteralPath (Join-Path $f 'gate.log') -Value @('[hotfix-check] ideas: 1 changed file(s)', $line) -Encoding utf8
    return $f
}
try {
    # T-2629: the watch reads an address the front door serves, and a 404 is an error read (it read a 404 from 31 Oct to
    # 1 Nov: never a clean sample, so never an early stop, and never a rollback)
    $publicReads = Get-Content -Raw (Join-Path $dockerDir '..\..\tests\ops\t2508_front_door_public_reads.json') | ConvertFrom-Json
    Check "the watch reads a front-door public read ($MmIdeasStatusPath)" (@($publicReads.public_reads) -contains $MmIdeasStatusPath)
    $script:asked = @()
    $s = Read-MmDecisionsSample -BaseUrl 'http://x' -Container 'c' -Inspect { 'healthy' } -Get { param($uri) $script:asked += $uri; [pscustomobject]@{ StatusCode = 200; Content = '{"fast_pass_failures":0,"error":null,"last_intraday_pass":"p1"}' } }
    Check 'the sample reads the front-door ideas status' (($script:asked -join ',') -eq "http://x$MmIdeasStatusPath" -and (Test-MmCleanSample $s))
    $nf = @{ Http = 404; TimedOut = $false; Health = 'healthy'; FastFailures = 0 }
    $v = Get-MmWatchVerdict -Samples @($nf, $nf, $nf)
    Check 'three 404 reads in a row: rollback' ($v.Rollback -and $v.Reason -like '*404*')
    $ok = @{ Http = 200; TimedOut = $false; Health = 'healthy'; FastFailures = 0; LastPass = 'p1' }
    Check 'clean reads: no rollback' (-not (Get-MmWatchVerdict -Samples @($ok, $ok, $ok)).Rollback)
    # T-1487: one in-session lane
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha $sha -LocalData $ld
    Check 'one service, no evidence: refused' (-not $d.Allowed)
    Check 'the refusal points to mm hotfix' ($d.Message -like 'T-1487*mm.ps1 hotfix*')
    $pass = HotfixFolder '20261023T053000Z-fee655e6-ideas' 'HOTFIX CHECK PASSED for fee655e6 (ideas) in 200 s - deploying only ideas.'
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha $sha -HotfixEvidence $pass -LocalData $ld
    Check 'passed hotfix evidence for this SHA and service: allowed as hotfix' ($d.Allowed -and $d.Lane -eq 'hotfix' -and $d.Evidence -eq $pass)
    $d = Get-MmInSessionDecision -Service @('web') -FullSha $sha -HotfixEvidence $pass -LocalData $ld
    Check 'evidence for another service: refused' (-not $d.Allowed -and $d.Message -like '*did not pass*')
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha $other -HotfixEvidence $pass -LocalData $ld
    Check 'evidence for another SHA: refused' (-not $d.Allowed)
    $refused = HotfixFolder '20261023T052656Z-fee655e6-ideas' '[hotfix-check] REFUSED: this change waits for 15:45 IST and the full gate:'
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha $sha -HotfixEvidence $refused -LocalData $ld
    Check 'a REFUSED hotfix check (the 10:56 run): refused' (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha $sha -HotfixEvidence ('/mnt/' + $pass.Substring(0, 1).ToLower() + '/' + ($pass.Substring(3) -replace '\\', '/')) -LocalData $ld
    Check 'a WSL /mnt/ evidence path is read on Windows' ($d.Allowed)
    $d = Get-MmInSessionDecision -Service @('ideas', 'web') -FullSha $sha -HotfixEvidence $pass -LocalData $ld
    Check 'two services: refused' (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha '' -HotfixEvidence $pass -LocalData $ld
    Check 'unknown commit: refused' (-not $d.Allowed)
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\good-history.txt') -Value @('bbbbbbbb', '11112222') -Encoding ascii
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha $other -ReuseImages -LocalData $ld
    Check 'reuse rollback to a smoke-passed commit: allowed as rollback' ($d.Allowed -and $d.Lane -eq 'rollback')
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha $other -LocalData $ld
    Check 'a good commit rebuilt (no -ReuseImages): refused' (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @('ideas') -FullSha $sha -ReuseImages -LocalData $ld
    Check 'reuse of a commit that never passed a smoke: refused' (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @() -FullSha $sha -AllowInSession -LocalData $ld
    Check '-AllowInSession without a reason: refused' (-not $d.Allowed -and $d.Message -like '*-Reason*')
    $d = Get-MmInSessionDecision -Service @() -FullSha $sha -AllowInSession -Reason "owner: web down`tat 11:00" -LocalData $ld
    Check '-AllowInSession with a reason: allowed, reason kept on one cell' ($d.Allowed -and $d.Lane -eq 'allow-in-session' -and $d.Evidence -eq 'reason: owner: web down at 11:00')
    # T-2208: the owner-approved emergency path, market-data only (services.json emergency_hotfix)
    Check 'emergency services: market-data only, never the collector or jobs' ((@(Get-MmServices -Kind emergency) -join ',') -eq 'market-data')
    $em = Get-MmEmergencyHotfix -Service 'market-data'
    Check 'no -OwnerReason: the normal lane (no emergency)' ($em.Allowed -and $em.Lane -eq '')
    $em = Get-MmEmergencyHotfix -Service 'market-data' -Found -Reason '  '
    Check '-OwnerReason empty: refused, asks for the reason' (-not $em.Allowed -and $em.Message -like "*needs the owner's reason*")
    foreach ($svc in @('jobs', 'collector', 'ideas')) {
        $em = Get-MmEmergencyHotfix -Service $svc -Found -Reason 'owner: chain wrong'
        Check "-OwnerReason for ${svc}: refused, market-data only" (-not $em.Allowed -and $em.Message -like '*is for market-data only*')
    }
    $em = Get-MmEmergencyHotfix -Service 'market-data' -Found -Reason "OI frozen`tsince 10:05 `"chain`"" -By 'utkar'
    Check "-OwnerReason for market-data: lane emergency, reason on one line, who ($($em.Evidence))" ($em.Allowed -and $em.Lane -eq 'emergency' -and $em.Evidence -eq "reason: OI frozen since 10:05 'chain'; by: utkar" -and $em.Reason -eq "OI frozen since 10:05 'chain'")
    $mdPass = HotfixFolder '20261030T050000Z-fee655e6-market-data' 'HOTFIX CHECK PASSED for fee655e6 (market-data) in 80 s - deploying only market-data.'
    $d = Get-MmInSessionDecision -Service @('market-data') -FullSha $sha -HotfixEvidence $mdPass -LocalData $ld -EmergencyReason 'OI frozen' -By 'utkar'
    Check "in session: market-data with the reason and its passed check: allowed as emergency ($($d.Evidence))" ($d.Allowed -and $d.Lane -eq 'emergency' -and $d.Evidence -eq "$mdPass; reason: OI frozen; by: utkar")
    $d = Get-MmInSessionDecision -Service @('market-data') -FullSha $sha -LocalData $ld -EmergencyReason 'OI frozen'
    Check 'in session: market-data with the reason but no passed check: refused' (-not $d.Allowed -and $d.Message -like 'T-2208*passed hotfix check*')
    $d = Get-MmInSessionDecision -Service @('market-data') -FullSha $sha -HotfixEvidence $pass -LocalData $ld -EmergencyReason 'OI frozen'
    Check "in session: the reason with another service's passed check: refused" (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @('jobs') -FullSha $sha -HotfixEvidence $mdPass -LocalData $ld -EmergencyReason 'OI frozen'
    Check 'in session: jobs with a reason: refused' (-not $d.Allowed -and $d.Message -like '*market-data only*')
    $d = Get-MmInSessionDecision -Service @('market-data', 'web') -FullSha $sha -HotfixEvidence $mdPass -LocalData $ld -EmergencyReason 'OI frozen'
    Check 'in session: two services with a reason: refused' (-not $d.Allowed)
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\good-history.txt') -Value @('bbbbbbbb') -Encoding ascii
    $d = Get-MmInSessionDecision -Service @('market-data') -FullSha $other -ReuseImages -LocalData $ld -EmergencyReason 'OI frozen' -By 'utkar'
    Check 'in session: the automatic rollback of market-data to a good commit: allowed as emergency-rollback' ($d.Allowed -and $d.Lane -eq 'emergency-rollback' -and $d.Evidence -like 'good-history; reason: OI frozen*')
    $d = Get-MmInSessionDecision -Service @('market-data') -FullSha $sha -HotfixEvidence $mdPass -LocalData $ld
    Check 'in session: market-data without the reason goes the normal way (allowed only by its evidence; Run-Docker refuses capture before)' ($d.Lane -ne 'emergency')
    Remove-Item -LiteralPath (Join-Path $ld 'deploy-smoke\good-history.txt') -ErrorAction SilentlyContinue
    $head = Resolve-MmFullSha -Repo (Join-Path $dockerDir '..\..') -Ref 'HEAD'
    Check 'Resolve-MmFullSha: HEAD is a full commit id' ($head -match '^[0-9a-f]{40}$')
    Check 'Resolve-MmFullSha: a made-up ref is empty' ((Resolve-MmFullSha -Repo (Join-Path $dockerDir '..\..') -Ref 'not-a-commit-t1487') -eq '')

    # T-1488: a deploy needs gate (or hotfix) evidence
    $e = Get-MmDeployEvidence -LocalData $ld -FullSha $sha -Ref 'fee655e6'
    Check 'fee655e6 without a gate log: refused, names the gate log and mm gate' (-not $e.Allowed -and $e.Message -like '*gate-logs\fee655e6\gate-fee655e6.log*mm gate fee655e6*')
    $gl = Join-Path $ld 'gate-logs\fee655e6'
    New-Item -ItemType Directory -Force -Path $gl | Out-Null
    Set-Content -LiteralPath (Join-Path $gl 'gate-fee655e6.log') -Value @('RELEASE GATE FAILED for fee655e6', 'EXIT=1') -Encoding ascii
    Check 'a FAILED gate log: refused' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha $sha).Allowed)
    Set-Content -LiteralPath (Join-Path $gl 'gate-fee655e6.log') -Value @('RELEASE GATE PASSED for fee655e6 - safe to push develop and main.', 'EXIT=0') -Encoding ascii
    $e = Get-MmDeployEvidence -LocalData $ld -FullSha $sha
    Check 'a PASSED gate log with EXIT=0: allowed as gate' ($e.Allowed -and $e.Lane -eq 'gate' -and $e.Evidence -like '*gate-fee655e6.log')
    Set-Content -LiteralPath (Join-Path $gl 'gate-fee655e6.log') -Value @('RELEASE GATE PASSED for fee655e6 - safe to push develop and main.', 'EXIT=2') -Encoding ascii
    Check 'PASSED line but the run exited non-zero: refused' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha $sha).Allowed)
    $gl2 = Join-Path $ld 'gate-logs\bbbbbbbb'
    New-Item -ItemType Directory -Force -Path $gl2 | Out-Null
    Set-Content -LiteralPath (Join-Path $gl2 'gate-bbbbbbbb.log') -Value @('RELEASE GATE PASSED for fee655e6', 'EXIT=0') -Encoding ascii
    Check 'a gate log whose PASSED line names another commit: refused' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha $other).Allowed)
    $tsv = Join-Path $ld 'deploy-smoke\hotfix\log.tsv'
    Set-Content -LiteralPath $tsv -Value @(
        "2026-10-23T05:26:58Z`tfee655e6`tideas`tffae037f`tREFUSED`t2s`t/mnt/x/none",
        "2026-10-23T05:30:00Z`tfee655e6`tideas`tffae037f`tPASSED`t200s`t$pass") -Encoding ascii
    $e = Get-MmDeployEvidence -LocalData $ld -FullSha $sha -Service 'ideas'
    Check 'one service with a passed hotfix check: allowed as hotfix-checked' ($e.Allowed -and $e.Lane -eq 'hotfix-checked' -and $e.Evidence -eq $pass)
    Check 'a passed hotfix check of ideas does not allow web' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha $sha -Service 'web').Allowed)
    Check 'a passed hotfix check does not allow the whole stack' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha $sha).Allowed)
    Check 'an unknown commit: refused' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha '' -Ref 'nope').Allowed)

    # T-1707: gate evidence matched by git tree. A fixture repository (never the real one): develop commit D, the
    # develop -> main merge commit M with D's tree, and a commit X with another tree.
    $fx = Join-Path $ld 'repo'
    New-Item -ItemType Directory -Force -Path $fx | Out-Null
    # T-1628: no inherited GIT_* variable may point these git runs at the real repository
    foreach ($k in @(Get-ChildItem Env: | Where-Object { $_.Name -like 'GIT_*' } | ForEach-Object { $_.Name } | Select-Object -Unique)) { [Environment]::SetEnvironmentVariable($k, $null, 'Process') }
    $g = @('-C', $fx, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', '-c', 'commit.gpgsign=false')
    & git -C $fx init -q 2>$null | Out-Null
    Set-Content -LiteralPath (Join-Path $fx 'a.txt') -Value 'one' -Encoding ascii
    & git @g add a.txt; & git @g commit -q -m develop | Out-Null
    $dev = (& git -C $fx rev-parse HEAD).Trim()
    $merge = (& git @g commit-tree "$dev^{tree}" -p $dev -m 'Merge pull request: develop' | Out-String).Trim()
    Set-Content -LiteralPath (Join-Path $fx 'a.txt') -Value 'two' -Encoding ascii
    & git @g commit -q -am other | Out-Null
    $x = (& git -C $fx rev-parse HEAD).Trim()
    Check 'fixture: the merge commit has the develop tree, another commit does not' ((Resolve-MmTree -Repo $fx -Ref $merge) -eq (Resolve-MmTree -Repo $fx -Ref $dev) -and (Resolve-MmTree -Repo $fx -Ref $x) -ne (Resolve-MmTree -Repo $fx -Ref $dev))
    $tl = Join-Path $ld 'tree-ld'
    $d8 = $dev.Substring(0, 8)
    New-Item -ItemType Directory -Force -Path (Join-Path $tl "gate-logs\$d8") | Out-Null
    # a gate log as run-gate.sh writes it before it records TREE= (the gated commit is resolved in the repository)
    Set-Content -LiteralPath (Join-Path $tl "gate-logs\$d8\gate-$d8.log") -Value @("RELEASE GATE PASSED for $d8 - safe to push develop and main.", 'EXIT=0') -Encoding ascii
    Check 'old rule (no -Repo): the main merge commit of a gated develop is refused' (-not (Get-MmGateEvidence -LocalData $tl -FullSha $merge))
    $e = Get-MmDeployEvidence -LocalData $tl -FullSha $merge -Repo $fx
    Check 'the main merge commit with the gated develop tree: allowed on the develop gate log' ($e.Allowed -and $e.Lane -eq 'gate' -and $e.Evidence -like "*gate-$d8.log")
    Check 'a commit with another tree: still refused' (-not (Get-MmDeployEvidence -LocalData $tl -FullSha $x -Repo $fx).Allowed)
    Set-Content -LiteralPath (Join-Path $tl "gate-logs\$d8\gate-$d8.log") -Value @("RELEASE GATE FAILED for $d8", 'EXIT=1') -Encoding ascii
    Check 'a FAILED gate of the same tree: refused' (-not (Get-MmDeployEvidence -LocalData $tl -FullSha $merge -Repo $fx).Allowed)
    # a log that records the tree (TREE=<git rev-parse <sha>^{tree}>) for a commit this repository does not have
    Set-Content -LiteralPath (Join-Path $tl "gate-logs\$d8\gate-$d8.log") -Value @("TREE=$(Resolve-MmTree -Repo $fx -Ref $dev)", 'RELEASE GATE PASSED for 0123abcd - safe to push develop and main.', 'EXIT=0') -Encoding ascii
    Check 'TREE= line of a commit not in the repository: matched by tree' ((Get-MmGateEvidence -LocalData $tl -FullSha $merge -Repo $fx) -like "*gate-$d8.log")
    Set-Content -LiteralPath (Join-Path $tl "gate-logs\$d8\gate-$d8.log") -Value @("TREE=$(Resolve-MmTree -Repo $fx -Ref $x)", "RELEASE GATE PASSED for $d8 - safe to push develop and main.", 'EXIT=0') -Encoding ascii
    Check 'a TREE= line that contradicts the repository: the repository wins' ((Get-MmGateEvidence -LocalData $tl -FullSha $merge -Repo $fx) -like "*gate-$d8.log" -and -not (Get-MmGateEvidence -LocalData $tl -FullSha $x -Repo $fx))
    # T-3378: X's own gate FAILED; X2 (same tree as X) passed. X stays refused (its own verdict stands), X2 is allowed.
    $x2 = (& git @g commit-tree "$x^{tree}" -p $x -m 'same tree as x' | Out-String).Trim()
    $x8 = $x.Substring(0, 8); $x28 = $x2.Substring(0, 8)
    foreach ($s8 in @($x8, $x28)) { New-Item -ItemType Directory -Force -Path (Join-Path $tl "gate-logs\$s8") | Out-Null }
    Set-Content -LiteralPath (Join-Path $tl "gate-logs\$x28\gate-$x28.log") -Value @("RELEASE GATE PASSED for $x28 - safe to push develop and main.", 'EXIT=0') -Encoding ascii
    Check 'T-3378: no own log, a passed log of the same tree: allowed (T-1707 unchanged)' ((Get-MmDeployEvidence -LocalData $tl -FullSha $x -Repo $fx).Allowed)
    Set-Content -LiteralPath (Join-Path $tl "gate-logs\$x8\gate-$x8.log") -Value @("RELEASE GATE FAILED for ${x8}: ops policy - do not push.", 'EXIT=1') -Encoding ascii
    $e = Get-MmDeployEvidence -LocalData $tl -FullSha $x -Repo $fx
    Check 'T-3378: its own gate FAILED: refused although a same-tree commit passed' (-not $e.Allowed -and $e.Message -like "*no passed gate*")
    Set-Content -LiteralPath (Join-Path $tl "gate-logs\$x8\gate-$x8.log") -Value @("RELEASE GATE PASSED for $x8 - safe to push develop and main.", 'EXIT=1') -Encoding ascii
    Check 'T-3378: its own PASSED line with a non-zero EXIT: refused' (-not (Get-MmDeployEvidence -LocalData $tl -FullSha $x -Repo $fx).Allowed)
    Check 'T-3378: the same-tree commit with its own pass: allowed' ((Get-MmDeployEvidence -LocalData $tl -FullSha $x2 -Repo $fx).Allowed)

    # T-1493: the post-deploy ideas watch. Stubbed samples, no HTTP, no Docker, no sleeping.
    function S([int]$http = 200, [string]$health = 'healthy', [int]$ff = 0, [string]$err = '', [string]$pass = '') { @{ Http = $http; Health = $health; FastFailures = $ff; Error = $err; LastPass = $pass } }
    function Watch([object[]]$seq) {
        $global:WatchSeq = $seq; $global:wi = 0; $script:waits = 0   # the last sample repeats
        $sb = { $s = $global:WatchSeq[[Math]::Min($global:wi, $global:WatchSeq.Count - 1)]; $global:wi++; return $s }
        return Invoke-MmDecisionsWatch -Seconds 100 -EverySeconds 20 -Sample $sb -Wait { param($n) $script:waits++ }
    }
    $v = Watch @((S 200 'healthy' 0 '' 't1'), (S 200 'healthy' 0 '' 't2'))
    Check "healthy ideas: kept ($($v.Samples.Count) reads, $script:waits waits, none slept)" (-not $v.Rollback -and $v.Samples.Count -eq 5 -and $script:waits -eq 4)
    $v = Watch @((S 503))
    Check "ideas status 503 every read: rollback after 3 reads ($($v.Reason))" ($v.Rollback -and $v.Samples.Count -eq 3 -and $v.Reason -like '*503 in 3 reads in a row*')
    $v = Watch @((S 0 'healthy'))
    Check 'no answer every read: rollback' ($v.Rollback -and $v.Reason -like '*answered nothing*')
    $v = Watch @((S 502), (S 502), (S 200), (S 502), (S 502))
    Check 'errors that never last 3 reads in a row: kept' (-not $v.Rollback)
    $v = Watch @((S 200 'unhealthy'))
    Check 'container unhealthy 3 checks in a row: rollback' ($v.Rollback -and $v.Reason -like '*unhealthy in 3 checks*')
    $v = Watch @((S 200 ''))
    Check 'container gone: rollback' ($v.Rollback -and $v.Reason -like '*not running*')
    $v = Watch @((S 200 'starting'))
    Check 'container still starting: kept' (-not $v.Rollback)
    $v = Watch @((S 200 'healthy' 1 'KeyError: x'), (S 200 'healthy' 2 "KeyError:`tx"))
    Check "a repeating fast-pass error (2 in a row): rollback with the error ($($v.Reason))" ($v.Rollback -and $v.Samples.Count -eq 2 -and $v.Reason -eq '2 fast passes in a row failed (KeyError: x)')
    $v = Watch @((S 200 'healthy' 1 'TimeoutError'), (S 200 'healthy' 0 '' 't9'))
    Check 'one failed fast pass, then a good one: kept' (-not $v.Rollback)
    $v = Watch @((S 200 'healthy' 0 '' 't1'))
    Check 'no new fast pass in the whole window (slowness / off-session): kept, only a note' (-not $v.Rollback -and @($v.Notes).Count -eq 1 -and $v.Notes[0] -like '*not a rollback*')
    # T-2309: early stop by session (300 s window = 15 reads every 20 s); the rollback rule is unchanged
    function WatchS([object[]]$seq, [string]$session) {
        $global:WatchSeq = $seq; $global:wi = 0; $script:waits = 0
        $sb = { $s = $global:WatchSeq[[Math]::Min($global:wi, $global:WatchSeq.Count - 1)]; $global:wi++; return $s }
        return Invoke-MmDecisionsWatch -Seconds 300 -EverySeconds 20 -Session $session -Sample $sb -Wait { param($n) $script:waits++ }
    }
    $v = WatchS @((S 200 'healthy' 0 '' 't1')) 'off'
    Check "off-session, clean reads: stops after 60 s (4 reads, 3 waits; got $($v.Samples.Count)/$($script:waits), $($v.Stopped))" (-not $v.Rollback -and $v.Samples.Count -eq 4 -and $script:waits -eq 3 -and $v.Stopped -like 'off-session*' -and -not @($v.Notes).Count)
    $v = WatchS @((S 200 'starting'), (S 200 'starting'), (S 200 'healthy' 0 '' 't1')) 'off'
    Check "off-session: the 60 s count starts at the first clean read ($($v.Samples.Count) reads)" (-not $v.Rollback -and $v.Samples.Count -eq 6 -and $v.Stopped)
    $v = WatchS @((S 503)) 'off'
    Check 'off-session, 503 every read: still a rollback after 3 reads' ($v.Rollback -and $v.Samples.Count -eq 3 -and -not $v.Stopped)
    $v = WatchS @((S 200 'healthy' 0 '' 't1'), (S 200 'healthy' 0 '' 't1'), (S 200 'healthy' 0 '' 't2'), (S 200 'healthy' 0 '' 't3')) 'in'
    Check "in session: stops once 2 new fast passes completed clean ($($v.Samples.Count) reads: $($v.Stopped))" (-not $v.Rollback -and $v.Samples.Count -eq 4 -and $v.Stopped -like 'in session*')
    $v = WatchS @((S 200 'healthy' 0 '' 't1')) 'in'
    Check "in session, no new pass: the full window ($($v.Samples.Count) reads, a note)" (-not $v.Rollback -and $v.Samples.Count -eq 15 -and -not $v.Stopped -and @($v.Notes).Count -eq 1)
    $v = WatchS @((S 200 'healthy' 1 'TimeoutError' 't1'), (S 200 'healthy' 0 '' 't2'), (S 200 'healthy' 0 '' 't3')) 'in'
    Check "in session, a failed fast pass earlier: no early stop, the full window ($($v.Samples.Count) reads)" (-not $v.Rollback -and $v.Samples.Count -eq 15 -and -not $v.Stopped)
    $v = WatchS @((S 200 'healthy' 0 '' 't1'), (S 200 'healthy' 1 'KeyError' 't2'), (S 200 'healthy' 2 'KeyError' 't2')) 'in'
    Check 'in session, repeating fast-pass error: still a rollback' ($v.Rollback -and $v.Samples.Count -eq 3)
    $v = WatchS @((S 200 'healthy' 0 '' 't1'), (S 200 'healthy' 0 '' 't2'), (S 200 'healthy' 0 '' 't3')) ''
    Check "session unknown: the full window ($($v.Samples.Count) reads)" ($v.Samples.Count -eq 15 -and -not $v.Stopped)
    $wsrc = Get-Content -Raw -LiteralPath (Join-Path $dockerDir '..\..\scripts\mm.ps1')
    Check 'mm.ps1 takes the session from the market schedule hold rule, never a clock literal' ($wsrc -match "Get-MarketHoursHold[^
]*market_calendar\.json'\)\)\.Held\) \{ 'in' \} else \{ 'off' \}" -and $wsrc -match '-Session \$session')
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\last-good.txt') -Value 'fee655e6' -Encoding ascii
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\good-history.txt') -Value @('fee655e6', 'bbbbbbbb') -Encoding ascii
    Remove-MmGoodSha -LocalData $ld -FullSha $sha
    Check 'a commit the watch rolled back is no rollback target any more' (-not (Test-MmGoodSha -LocalData $ld -FullSha $sha) -and (Test-MmGoodSha -LocalData $ld -FullSha $other) -and -not (Test-Path -LiteralPath (Join-Path $ld 'deploy-smoke\last-good.txt')))
    # T-2355: a bare rollback goes to the release BEFORE the current one, never the current one again
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\last-good.txt') -Value 'd4127a602' -Encoding ascii
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\good-history.txt') -Value @('d4127a60', '43f9fa63', '1f7c2c80') -Encoding ascii
    Check 'bare rollback = the previous good release' ((Get-MmRollbackSha -LocalData $ld) -eq '43f9fa63')
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\good-history.txt') -Value @('d4127a60') -Encoding ascii
    Check 'no earlier good release: no target' ((Get-MmRollbackSha -LocalData $ld) -eq '')
    Remove-Item -LiteralPath (Join-Path $ld 'deploy-smoke\last-good.txt'), (Join-Path $ld 'deploy-smoke\good-history.txt') -ErrorAction SilentlyContinue

    # T-1488: the one record, every column on one line
    Add-MmDeployRecord -LocalData $ld -Sha 'fee655e6' -Services 'ideas' -Outcome 'DEPLOYED, smoke passed' -Folder 'd:/x' -Lane 'hotfix' -Evidence "a`tb"
    Add-MmDeployRecord -LocalData $ld -Sha 'ffae037f' -Outcome 'ROLLBACK after fee655e6' -Lane 'auto-rollback' -Evidence 'good: last-good.txt'
    # T-1791: the AIAD lock digest of the deployed commit, read from the commit itself (this repository's HEAD)
    $repoRoot = (Resolve-Path (Join-Path $dockerDir '..\..')).Path
    $lockHead = ((& git -C $repoRoot rev-parse HEAD) | Out-String).Trim()
    Add-MmDeployRecord -LocalData $ld -Sha $lockHead -Outcome 'DEPLOYED, smoke passed' -Lane 'gate' -Evidence 'gate: x' -Repo $repoRoot
    $rows = @(Get-Content -LiteralPath (Join-Path $ld 'deploy-smoke\deploy-log.tsv'))
    $c0 = $rows[0] -split "`t"; $c1 = $rows[1] -split "`t"; $c2 = $rows[2] -split "`t"
    Check 'deploy-log.tsv: 9 columns with lane, evidence, the AIAD lock and the commits' ($rows.Count -eq 3 -and $c0.Count -eq 9 -and $c0[5] -eq 'hotfix' -and $c0[6] -eq 'a b' -and $c0[7] -eq 'aiad-lock none' -and $c0[8] -eq 'commits none')
    Check 'deploy-log.tsv: no repository: commits none' ($c1[8] -eq 'commits none')
    Check 'deploy-log.tsv: at most 300 commits are listed' (($c2[8] -split ',').Count -le 300)
    # T-2589: the commits since the previous passed release, read from the fixture repository above (develop commit
    # deployed, then the other commit): the gate runs this test in an archive copy with no git history of its own
    $ld2 = Join-Path $ld 'commits'
    Add-MmDeployRecord -LocalData $ld2 -Sha $dev -Outcome 'DEPLOYED, smoke passed' -Lane 'gate'
    Add-MmDeployRecord -LocalData $ld2 -Sha $x -Outcome 'SMOKE FAILED (smoke exit 1)' -Lane 'gate' -Repo $fx
    Add-MmDeployRecord -LocalData $ld2 -Sha $x -Outcome 'DEPLOYED, smoke passed' -Lane 'gate' -Repo $fx
    $wantCommits = "commits $($x.Substring(0, 8))"
    $r2 = @(Get-Content -LiteralPath (Join-Path $ld2 'deploy-smoke\deploy-log.tsv'))
    $k1 = ($r2[1] -split "`t")[8]; $k2 = ($r2[2] -split "`t")[8]
    Check "deploy-log.tsv: the commits since the previous passed release ($k2)" ($k1 -eq $wantCommits -and $k2 -eq $wantCommits)
    Check 'deploy-log.tsv: no service means all' ($c1[2] -eq 'all' -and $c1[5] -eq 'auto-rollback')
    # T-2208: the emergency row as scripts\mm.ps1 hotfix -OwnerReason records it (lane, the check folder, reason, who)
    $em = Get-MmEmergencyHotfix -Service 'market-data' -Found -Reason "OI frozen`r`nsince 10:05" -By 'utkar'
    Add-MmDeployRecord -LocalData $ld -Sha 'fee655e6' -Services 'market-data' -Outcome 'DEPLOYED, smoke passed' -Lane $em.Lane -Evidence "$mdPass; $($em.Evidence)"
    $c3 = @(Get-Content -LiteralPath (Join-Path $ld 'deploy-smoke\deploy-log.tsv'))[3] -split "`t"
    Check "deploy-log.tsv: the emergency row ($($c3[5]) | $($c3[6]))" ($c3.Count -eq 9 -and $c3[2] -eq 'market-data' -and $c3[5] -eq 'emergency' -and $c3[6] -eq "$mdPass; reason: OI frozen since 10:05; by: utkar")
    $mmSrc = Get-Content -Raw -LiteralPath (Join-Path $dockerDir '..\..\scripts\mm.ps1')
    Check 'mm.ps1 hotfix records lane emergency with the check folder and the reason, and passes the reason to Run-Docker' (
        $mmSrc -match [regex]::Escape('$script:Lane = $em.Lane; $script:LaneEvidence = "$evidence; $($em.Evidence)"') -and
        $mmSrc -match [regex]::Escape("`$a += @('-EmergencyReason', `$script:EmergencyReason)") -and
        $mmSrc -match [regex]::Escape("`$checkArgs += '--owner-approved'"))
    # T-3557: the committed blob's exact bytes (a file handle, not PowerShell's line pipeline, which dropped the CRs of
    # a CRLF copy and so expected another digest than the committed file's)
    $lockFile = Join-Path $ld 'aiad-lock.blob'
    $lp = Start-Process -FilePath 'git' -ArgumentList @('-C', "`"$repoRoot`"", 'cat-file', 'blob', "${lockHead}:ai/requirements/runtime.lock.txt") -NoNewWindow -Wait -PassThru -RedirectStandardOutput $lockFile
    $want = if ($lp.ExitCode -eq 0) { (Get-FileHash -Algorithm SHA256 -LiteralPath $lockFile).Hash.ToLowerInvariant() } else { 'git cat-file failed' }
    Check "deploy-log.tsv: the AIAD lock digest is the committed file's sha256 ($($c2[7]))" ($c2[7] -eq "aiad-lock sha256:$want")

    # T-1488: scripts\mm.ps1 deploy/rollback, with MM_EVIDENCE_ONLY_ROOT (it stops after the evidence check: nothing deploys)
    $mm = Join-Path $dockerDir '..\..\scripts\mm.ps1'
    $mmLd = Join-Path $ld 'mm'
    New-Item -ItemType Directory -Force -Path (Join-Path $mmLd 'deploy-smoke') | Out-Null
    $h8 = $head.Substring(0, 8)
    function Mm([string[]]$a) {
        $env:MM_EVIDENCE_ONLY_ROOT = $mmLd
        try { $out = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $mm @a 2>&1 | Out-String); return @{ Code = $LASTEXITCODE; Out = $out } }
        finally { Remove-Item Env:\MM_EVIDENCE_ONLY_ROOT -ErrorAction SilentlyContinue }
    }
    $r = Mm @('deploy', $head)
    Check 'mm deploy HEAD without a gate log: exit 2, refused' ($r.Code -eq 2 -and $r.Out -like "*refused: $h8 has no passed gate*")
    $r = Mm @('deploy', 'not-a-commit-t1488')
    Check 'mm deploy of an unknown ref: exit 2' ($r.Code -eq 2 -and $r.Out -like '*not a commit*')
    $r = Mm @('deploy', $head, '-NoGate')
    Check 'mm deploy -NoGate without a reason: exit 2' ($r.Code -eq 2 -and $r.Out -like '*-NoGate needs a reason*')
    $r = Mm @('deploy', $head, 'ideas', '-NoGate', 'weekend: targeted tests passed')
    Check 'mm deploy -NoGate with a reason: allowed as no-gate' ($r.Code -eq 0 -and $r.Out -like '*evidence OK (no-gate: reason: weekend*')
    New-Item -ItemType Directory -Force -Path (Join-Path $mmLd "gate-logs\$h8") | Out-Null
    Set-Content -LiteralPath (Join-Path $mmLd "gate-logs\$h8\gate-$h8.log") -Value @("RELEASE GATE PASSED for $h8 - safe to push develop and main.", 'EXIT=0') -Encoding ascii
    $r = Mm @('deploy', $head)
    Check 'mm deploy HEAD with its passed gate log: allowed as gate' ($r.Code -eq 0 -and $r.Out -like '*evidence OK (gate:*')
    # T-2123: `deploy collector` is the only way to change the collector: refused in the change freeze (no override),
    # allowed off-market with the gate evidence; naming the collector as an app service is refused
    $env:MM_TEST_CLOCK = '1'
    try {
        $env:MM_NOW = '2026-10-21T10:00:00+05:30'
        $r = Mm @('deploy', 'collector', $head)
        Check "mm deploy collector in session: refused, exit 2 ($($r.Out.Trim()))" ($r.Code -eq 2 -and $r.Out -like '*collector is changed only off-market*')
        $r = Mm @('deploy', 'collector', $head, '-NoGate', 'owner: please')
        Check 'mm deploy collector in session with -NoGate: still refused' ($r.Code -eq 2 -and $r.Out -like '*only off-market*')
        $env:MM_NOW = '2026-11-09T10:00:00+05:30'
        $r = Mm @('deploy', 'collector', $head)
        Check "mm deploy collector the day after the dated exception: refused ($($r.Out.Trim()))" ($r.Code -eq 2 -and $r.Out -like '*only off-market*')
        $env:MM_NOW = '2026-11-08T14:30:00+05:30'
        $r = Mm @('deploy', 'collector', $head)
        # T-3159 (12 Nov 2026): the Muhurat exception is spent and deploy\ops.conf COLLECTOR_SESSION_DEPLOY_ON is empty, so its
        # own day is refused like any session (the allowed path is tests/ops/test_t2123_collector_isolation.py's)
        Check "mm deploy collector on the spent exception's day: refused ($($r.Out.Trim()))" ($r.Code -eq 2 -and $r.Out -like '*only off-market*')
        $env:MM_NOW = '2026-10-24T10:00:00+05:30'
        $r = Mm @('deploy', 'collector', $head)
        Check "mm deploy collector off-market with its gate: allowed ($($r.Out.Trim()))" ($r.Code -eq 0 -and $r.Out -like '*evidence OK (gate:*')
    } finally { Remove-Item Env:\MM_NOW, Env:\MM_TEST_CLOCK -ErrorAction SilentlyContinue }
    $r = Mm @('deploy', $head, 'collector')
    Check 'mm deploy <sha> collector: refused (deploy collector)' ($r.Code -eq 2 -and $r.Out -like '*deploy collector*')
    $r = Mm @('rollback', $head, 'ideas')
    Check 'mm rollback to a commit that never passed a smoke: exit 2' ($r.Code -eq 2 -and $r.Out -like '*not a smoke-passed commit*')
    Set-Content -LiteralPath (Join-Path $mmLd 'deploy-smoke\good-history.txt') -Value @($h8) -Encoding ascii
    $r = Mm @('rollback', $head, 'ideas')
    Check 'mm rollback to a smoke-passed commit: allowed' ($r.Code -eq 0 -and $r.Out -like '*evidence OK (rollback*')
    # T-2208: the refusals come before any check or deploy (only refused cases run here: an allowed hotfix would deploy)
    foreach ($svc in @('jobs', 'collector')) {
        $r = Mm @('hotfix', $head, $svc, '-OwnerReason', 'owner: data wrong')
        Check "mm hotfix $svc -OwnerReason: exit 2 before any check, market-data only" ($r.Code -eq 2 -and $r.Out -like '*-OwnerReason is for market-data only*' -and $r.Out -notlike '*hotfix-check.sh*')
    }
    $r = Mm @('hotfix', $head, 'market-data', '-OwnerReason')
    Check 'mm hotfix market-data -OwnerReason without a reason: exit 2 before any check' ($r.Code -eq 2 -and $r.Out -like "*needs the owner's reason*" -and $r.Out -notlike '*hotfix-check.sh*')
} finally {
    Remove-Item -LiteralPath $ld -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Output "deploy evidence: $bad case(s) wrong"; exit 1 }
Write-Output 'deploy evidence: PASSED'
