#Requires -Version 5.1
# Owner, 12 Nov 2026: "one gate (about 5 min), deploy the app (about 10 min), then deploy the collector (about 5 min).
# Can these times also be optimised until 2 Dec?" The dated switch RELEASE_FAST_UNTIL (PowerShell reader), `mm release`
# (gate + app deploy + collector deploy, stop at the first failure, one timing table), the collector image reused when
# its build context is unchanged, and the "kept running" fact the ideas watch asks. docker is stubbed (functions win over
# programs) and the release's steps run a recording stub script (MM_RELEASE_CHILD), so nothing is gated, built or deployed.
# Every check fails on the old code (no switch reader, no release command, every collector deploy built, every deploy
# covering ideas watched it).
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-ReleaseSteps.ps1
$dockerDir = Split-Path $PSScriptRoot -Parent
$repoRoot = (Resolve-Path (Join-Path $dockerDir '..\..')).Path
. (Join-Path $dockerDir 'MarketHoursHold.ps1')
. (Join-Path $dockerDir 'DeployImages.ps1')
. (Join-Path $dockerDir 'ReleaseSteps.ps1')
$global:Images = @{}
$global:Inspect = @{}
function docker {
    $global:LASTEXITCODE = 0
    $last = "$($args[-1])"
    if ($args[0] -eq 'image' -and $args[1] -eq 'ls') { if ($global:Images.ContainsKey("$($args[3])")) { return $global:Images["$($args[3])"] }; return }
    if ($args[0] -eq 'tag') { $global:Images["$($args[2])"] = $global:Images["$($args[1])"]; return }
    if ($args[0] -eq 'inspect') { if ($global:Inspect.ContainsKey($last)) { return $global:Inspect[$last] }; $global:LASTEXITCODE = 1; return }
}
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }
$tmp = Join-Path ([IO.Path]::GetTempPath()) "mm-release-steps-$PID"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
try {
    # 1. the switch: on through the date (IST, inclusive), off the next day by itself; MM_NOW only under MM_TEST_CLOCK=1
    $conf = Join-Path $tmp 'ops.conf'
    Set-Content -LiteralPath $conf -Value @('RELEASE_FAST_UNTIL=2026-12-02', 'RELEASE_FAST_WHY="owner, 12 Nov 2026: test"') -Encoding ascii
    $env:MM_TEST_CLOCK = '1'
    try {
        $env:MM_NOW = '2026-11-12T21:00:00+05:30'; $f = Test-MmReleaseFast -ConfPath $conf
        Check "switch on before the date, one line naming it ($($f.Line))" ($f.On -and $f.Line -like '*until 2026-12-02*owner, 12 Nov 2026*')
        $env:MM_NOW = '2026-12-02T23:59:00+05:30'; Check 'switch on through the last day (IST)' ((Test-MmReleaseFast -ConfPath $conf).On)
        $env:MM_NOW = '2026-12-02T19:00:00+00:00'; Check 'switch off at 00:30 IST on 3 Dec' (-not (Test-MmReleaseFast -ConfPath $conf).On)
        $env:MM_NOW = '2026-12-03T08:00:00+05:30'; $f = Test-MmReleaseFast -ConfPath $conf
        Check 'switch off the next day, no line' (-not $f.On -and -not $f.Line)
        foreach ($badDate in @('', '2 Dec', '2026-12-2')) {
            Set-Content -LiteralPath $conf -Value "RELEASE_FAST_UNTIL=$badDate" -Encoding ascii
            $env:MM_NOW = '2026-11-12T21:00:00+05:30'
            Check "an empty or malformed date ('$badDate') is off" (-not (Test-MmReleaseFast -ConfPath $conf).On)
        }
        Set-Content -LiteralPath $conf -Value 'RELEASE_FAST_UNTIL=2000-01-01' -Encoding ascii
        Remove-Item Env:\MM_TEST_CLOCK; $env:MM_NOW = '1999-12-31T12:00:00+05:30'
        Check 'MM_NOW outside MM_TEST_CLOCK=1 never moves the switch' (-not (Test-MmReleaseFast -ConfPath $conf).On)
    } finally { Remove-Item Env:\MM_NOW, Env:\MM_TEST_CLOCK -ErrorAction SilentlyContinue }

    # 2. the steps run in order, each timed; the first failure stops the rest
    $script:ran = @()
    $steps = @(@{ Name = 'gate'; Run = { $script:ran += 'gate'; 0 } }, @{ Name = 'deploy app'; Run = { $script:ran += 'app'; 3 } },
        @{ Name = 'deploy collector'; Run = { $script:ran += 'collector'; 0 } })
    $r = Invoke-MmReleaseSteps -Steps $steps
    Check "a failed step stops the release: ran $($script:ran -join ',')" (($script:ran -join ',') -eq 'gate,app' -and $r.Exit -eq 3)
    Check 'the rows say passed, FAILED, not run' ((@($r.Rows | ForEach-Object { $_.Status }) -join ',') -eq 'passed,FAILED,not run')
    $r = Invoke-MmReleaseSteps -Steps @(@{ Name = 'gate'; Run = { throw 'boom' } }, @{ Name = 'deploy app'; Run = { 0 } })
    Check 'a step that throws is a failure (exit 1) and stops the release' ($r.Exit -eq 1 -and $r.Rows[1].Status -eq 'not run')
    $ticks = @([datetime]'2026-11-12T00:00:00', [datetime]'2026-11-12T00:01:05'); $script:tick = 0
    $r = Invoke-MmReleaseSteps -Steps @(@{ Name = 'gate'; Run = { 0 } }) -Clock { $v = $ticks[$script:tick]; $script:tick++; $v }
    $table = Format-MmReleaseTable -Rows $r.Rows -Before @{ gate = '5m 14s' }
    Check "one timing table with the step's time, the measured before and a total ($($table -join ' | '))" (
        $r.Rows[0].Seconds -eq 65 -and ($table -join "`n") -match 'gate\s+passed\s+1m 05s\s+5m 14s' -and $table[-1] -match '^total\s+1m 05s')
    $ld = Join-Path $tmp 'ld'
    Add-MmReleaseTimings -LocalData $ld -Sha 'abcd1234' -Rows $r.Rows
    $tsv = @(Get-Content -LiteralPath (Join-Path $ld 'deploy-smoke\release-timings.tsv'))
    Check 'release-timings.tsv: a header and one row per step' ($tsv.Count -eq 2 -and $tsv[1] -match "`tabcd1234`tgate`t65`t0$")

    # 3. the collector's fingerprint: its build context and its recipe, nothing else
    $ctx = Join-Path $tmp 'feed'; New-Item -ItemType Directory -Force -Path (Join-Path $ctx 'collector') | Out-Null
    Set-Content -LiteralPath (Join-Path $ctx 'collector\main.py') -Value 'one' -Encoding ascii
    Set-Content -LiteralPath (Join-Path $ctx 'req.txt') -Value 'a==1' -Encoding ascii
    $compose = Join-Path $tmp 'compose.feed.yaml'; Set-Content -LiteralPath $compose -Value 'recipe one' -Encoding ascii
    $a = Get-MmFeedInputs -ContextDir $ctx -ComposeFile $compose
    Check 'fingerprint: the same content gives the same value' ($a -and $a -eq (Get-MmFeedInputs -ContextDir $ctx -ComposeFile $compose))
    Set-Content -LiteralPath (Join-Path $ctx 'collector\main.py') -Value 'two' -Encoding ascii
    $b = Get-MmFeedInputs -ContextDir $ctx -ComposeFile $compose
    Check 'fingerprint: a changed file of the context changes it' ($b -and $b -ne $a)
    Set-Content -LiteralPath $compose -Value 'recipe two' -Encoding ascii
    Check 'fingerprint: a changed recipe changes it' ((Get-MmFeedInputs -ContextDir $ctx -ComposeFile $compose) -ne $b)
    Rename-Item -LiteralPath (Join-Path $ctx 'req.txt') -NewName 'req2.txt'
    Set-Content -LiteralPath $compose -Value 'recipe one' -Encoding ascii
    Check 'fingerprint: a renamed file changes it' ((Get-MmFeedInputs -ContextDir $ctx -ComposeFile $compose) -ne $b)
    Check 'fingerprint: no context = cannot tell (empty, build)' ((Get-MmFeedInputs -ContextDir (Join-Path $tmp 'none') -ComposeFile $compose) -eq '')

    # 4. the collector image of a running commit with the same fingerprint is reused (retag, no build); anything else builds
    $global:Images = @{ 'marketmind/collector:run11111' = 'id-run'; 'marketmind/collector:prod' = 'id-run' }
    Save-MmFeedInputs -LocalData $ld -Sha8 'run11111' -Inputs 'fp-1'
    $from = Restore-MmUnchangedFeedImage -LocalData $ld -Sha8 'new22222' -Inputs 'fp-1' -Candidates @('run11111')
    Check "same fingerprint: the running commit's image, tagged :<sha8> and :prod ($from)" ($from -eq 'run11111' -and $global:Images['marketmind/collector:new22222'] -eq 'id-run' -and $global:Images['marketmind/collector:prod'] -eq 'id-run')
    $global:Images = @{ 'marketmind/collector:run11111' = 'id-run' }
    Check 'another fingerprint: build' ((Restore-MmUnchangedFeedImage -LocalData $ld -Sha8 'new22222' -Inputs 'fp-2' -Candidates @('run11111')) -eq '' -and -not $global:Images.ContainsKey('marketmind/collector:new22222'))
    Check 'an unknown fingerprint never matches' ((Restore-MmUnchangedFeedImage -LocalData $ld -Sha8 'new22222' -Inputs '' -Candidates @('run11111')) -eq '')
    Check 'no fingerprint saved for the running commit: build' ((Restore-MmUnchangedFeedImage -LocalData $ld -Sha8 'new22222' -Inputs 'fp-1' -Candidates @('other333')) -eq '')
    $global:Images = @{}
    Check 'the running image is gone: build' ((Restore-MmUnchangedFeedImage -LocalData $ld -Sha8 'new22222' -Inputs 'fp-1' -Candidates @('run11111')) -eq '')
    $rd = Get-Content -LiteralPath (Join-Path $dockerDir 'Run-Docker.ps1') -Raw
    $feedUp = $rd.Substring($rd.IndexOf("'feed-up' {"))
    Check 'Run-Docker feed-up asks the switch, reuses before it builds, and saves the fingerprint' (
        $feedUp.IndexOf('Test-MmReleaseFast') -gt 0 -and $feedUp.IndexOf('Restore-MmUnchangedFeedImage') -lt $feedUp.IndexOf('build @FeedServices') -and
        $feedUp.IndexOf('Save-MmFeedInputs') -gt $feedUp.IndexOf('build @FeedServices'))
    Check 'Run-Docker builds web (and ai, Pipeline 17 Nov 2026) in the first pass beside ideas and jobs' (
        $rd -match [regex]::Escape("`$firstPass = @(`$firstOfRecipe + @(@('web') | Where-Object { `$_ -in `$buildServices }) +") -and
        $rd -match [regex]::Escape("@(@(`$AiServices) | Where-Object { `$_ -in `$buildServices -and `$buildProfile.Count -gt 0 }))"))

    # 5. kept running = started before the deploy began; any doubt = not kept (watched as before)
    $since = [datetime]::Parse('2026-11-12T00:00:30Z', [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal)
    $global:Inspect = @{ 'c-old' = 'true 2026-11-12T00:00:00.123456789Z'; 'c-new' = 'true 2026-11-12T00:01:00.5Z'; 'c-stopped' = 'false 2026-11-12T00:00:00Z'; 'c-odd' = 'true yesterday' }
    Check 'started before the deploy (nanoseconds in the time): kept' (Test-MmKeptRunning -Name 'c-old' -Since $since)
    Check 'started during the deploy: not kept' (-not (Test-MmKeptRunning -Name 'c-new' -Since $since))
    Check 'not running: not kept' (-not (Test-MmKeptRunning -Name 'c-stopped' -Since $since))
    Check 'an unreadable start time: not kept' (-not (Test-MmKeptRunning -Name 'c-odd' -Since $since))
    Check 'no container: not kept' (-not (Test-MmKeptRunning -Name 'c-none' -Since $since))
    $mmSrc = Get-Content -LiteralPath (Join-Path $repoRoot 'scripts\mm.ps1') -Raw
    Check 'the ideas watch asks the switch and the kept-running fact of every Python service' (
        $mmSrc -match [regex]::Escape("function WatchDecisions([string]`$service, [datetime]`$DeployStart") -and
        $mmSrc -match [regex]::Escape("Test-MmKeptRunning -Name `"`$(`$ProdEnv.name)-`$_`" -Since `$DeployStart") -and
        $mmSrc -match [regex]::Escape("WatchDecisions `$service `$deployStart"))

    # 6. mm release: gate, deploy app, deploy collector, in order, stopping at the first failure; a passed gate of the
    # same commit is not run again; any time (T-3802)
    $head = "$(& git -C $repoRoot rev-parse HEAD)".Trim(); $h8 = $head.Substring(0, 8)
    $mmLd = Join-Path $tmp 'mm'; New-Item -ItemType Directory -Force -Path (Join-Path $mmLd 'deploy-smoke') | Out-Null
    $calls = Join-Path $tmp 'calls.txt'
    $stub = Join-Path $tmp 'child.ps1'
    Set-Content -LiteralPath $stub -Encoding ascii -Value @(
        'Add-Content -LiteralPath $env:MM_STUB_CALLS -Value ($args -join " ")',
        'if ($env:MM_STUB_FAIL -and ($args -join " ") -like "$($env:MM_STUB_FAIL)*") { exit 1 }',
        'exit 0')
    $mm = Join-Path $repoRoot 'scripts\mm.ps1'
    function Release([string]$now, [string]$fail = '', [string[]]$more = @()) {
        Remove-Item -LiteralPath $calls -ErrorAction SilentlyContinue
        $env:MM_EVIDENCE_ONLY_ROOT = $mmLd; $env:MM_RELEASE_CHILD = $stub; $env:MM_STUB_CALLS = $calls; $env:MM_STUB_FAIL = $fail
        $env:MM_TEST_CLOCK = '1'; $env:MM_NOW = $now
        try {
            $out = (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $mm release $head @more 2>&1 | Out-String)
            return @{ Code = $LASTEXITCODE; Out = $out; Calls = @(if (Test-Path -LiteralPath $calls) { Get-Content -LiteralPath $calls }) }
        } finally { Remove-Item Env:\MM_EVIDENCE_ONLY_ROOT, Env:\MM_RELEASE_CHILD, Env:\MM_STUB_CALLS, Env:\MM_STUB_FAIL, Env:\MM_TEST_CLOCK, Env:\MM_NOW -ErrorAction SilentlyContinue }
    }
    $off = '2026-10-24T10:00:00+05:30'   # a Saturday: off-market
    $r = Release $off
    Check "release: gate, deploy, deploy collector, push, pull request in order, exit 0 ($($r.Calls -join ' | '))" (
        $r.Code -eq 0 -and ($r.Calls -join '|') -eq "gate $head|deploy $head|deploy collector $head|push-develop $head|pr-develop $head")
    Check 'release: one timing table with a total' ($r.Out -match 'step\s+result\s+took' -and $r.Out -match 'total')
    # Pipeline 17 Nov 2026: one plain progress line per step with its seconds
    Check 'release: a progress line per step (i/n, result, seconds)' (
        $r.Out -match 'release step 1/5 gate: passed in \d+ s' -and $r.Out -match 'release step 5/5 pull request: passed in \d+ s')
    $r = Release $off '' @('-NoPush')
    Check "release -NoPush: no push, no pull request, said ($($r.Calls -join ' | '))" (
        $r.Code -eq 0 -and ($r.Calls -join '|') -eq "gate $head|deploy $head|deploy collector $head" -and $r.Out -match 'push develop: skipped, -NoPush')
    # the collector runs the commit being released already (nothing it is built from changed): its deploy is skipped
    Set-Content -LiteralPath (Join-Path $mmLd 'deploy-smoke\last-good-collector.txt') -Value $head -Encoding ascii
    $r = Release $off
    Check "release: the collector is not deployed when nothing it is built from changed ($($r.Calls -join ' | '))" (
        $r.Code -eq 0 -and ($r.Calls -join '|') -eq "gate $head|deploy $head|push-develop $head|pr-develop $head" -and $r.Out -match 'deploy collector: skipped, nothing the collector is built from changed')
    Remove-Item -LiteralPath (Join-Path $mmLd 'deploy-smoke\last-good-collector.txt')
    Check 'collector skip: no running commit recorded = deploy' ((Get-MmCollectorReleaseSkip -Repo $repoRoot -FullSha $head -Running '') -eq '')
    Check 'collector skip: git cannot tell = deploy' ((Get-MmCollectorReleaseSkip -Repo $repoRoot -FullSha $head -Running 'feedfacefeedface') -eq '')
    $r = Release $off 'deploy'
    Check "release: the first failure stops it (no collector deploy) and says so ($($r.Calls -join ' | '))" (
        $r.Code -eq 1 -and ($r.Calls -join '|') -eq "gate $head|deploy $head" -and $r.Out -match 'not run' -and $r.Out -match 'STOPPED')
    $r = Release $off 'gate'
    Check 'release: a failed gate deploys nothing' ($r.Code -eq 1 -and ($r.Calls -join '|') -eq "gate $head")
    # T-3802 (owner 17 Nov 2026): a release runs in session too: gate and the app deploy (which restarts only what the
    # change reaches); the collector step is skipped for its window, never refused
    $r = Release '2026-10-21T10:00:00+05:30'   # a Wednesday in session
    Check "release in session: gate, deploy app, no collector deploy ($($r.Calls -join ' | '))" (
        $r.Code -eq 0 -and ($r.Calls -join '|') -eq "gate $head|deploy $head|push-develop $head|pr-develop $head")
    # safety review S5: an in-session deploy that restarted nothing (4) or only part (5) stops the release: no push, no PR
    Set-Content -LiteralPath $stub -Encoding ascii -Value @(
        'Add-Content -LiteralPath $env:MM_STUB_CALLS -Value ($args -join " ")',
        'if (($args -join " ") -like "deploy *" -and ($args -join " ") -notlike "deploy collector*") { exit [int]$env:MM_STUB_DEPLOY_EXIT }',
        'exit 0')
    foreach ($code in @(4, 5)) {
        $env:MM_STUB_DEPLOY_EXIT = "$code"
        $r = Release '2026-10-21T10:00:00+05:30'
        Check "release with a deploy exit $code in session: stops, nothing pushed ($($r.Calls -join ' | '))" (
            $r.Code -eq $code -and ($r.Calls -join '|') -eq "gate $head|deploy $head" -and $r.Out -match 'nothing pushed')
    }
    Remove-Item Env:\MM_STUB_DEPLOY_EXIT -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path (Join-Path $mmLd "gate-logs\$h8") | Out-Null
    Set-Content -LiteralPath (Join-Path $mmLd "gate-logs\$h8\gate-$h8.log") -Value @("RELEASE GATE PASSED for $h8 (change-impact)", 'EXIT=0') -Encoding ascii
    $r = Release $off
    Check "release with a passed gate of this commit: the gate is not run again ($($r.Calls -join ' | '))" (
        $r.Code -eq 0 -and ($r.Calls -join '|') -eq "deploy $head|deploy collector $head|push-develop $head|pr-develop $head" -and $r.Out -match 'already passed')
    $rows = @(Get-Content -LiteralPath (Join-Path $mmLd 'deploy-smoke\release-timings.tsv'))
    Check 'release: every run adds its step rows to release-timings.tsv' ($rows.Count -gt 5 -and $rows[-1] -match "`t$h8`tpull request`t" -and $rows[-3] -match "`t$h8`tdeploy collector`t")
} catch { $bad++; Write-Output "FAIL the test stopped: $($_.Exception.Message)" } finally { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }

if ($bad) { Write-Output "FAILED: $bad check(s)"; exit 1 }
Write-Output 'PASSED'
exit 0
