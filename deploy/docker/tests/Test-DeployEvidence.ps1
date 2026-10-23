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
    Set-Content -LiteralPath (Join-Path $f 'gate.log') -Value @('[hotfix-check] decisions: 1 changed file(s)', $line) -Encoding utf8
    return $f
}
try {
    # T-1487: one in-session lane
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha $sha -LocalData $ld
    Check 'one service, no evidence: refused' (-not $d.Allowed)
    Check 'the refusal points to mm hotfix' ($d.Message -like 'T-1487*mm.ps1 hotfix*')
    $pass = HotfixFolder '20261023T053000Z-fee655e6-decisions' 'HOTFIX CHECK PASSED for fee655e6 (decisions) in 200 s - deploying only decisions.'
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha $sha -HotfixEvidence $pass -LocalData $ld
    Check 'passed hotfix evidence for this SHA and service: allowed as hotfix' ($d.Allowed -and $d.Lane -eq 'hotfix' -and $d.Evidence -eq $pass)
    $d = Get-MmInSessionDecision -Service @('web') -FullSha $sha -HotfixEvidence $pass -LocalData $ld
    Check 'evidence for another service: refused' (-not $d.Allowed -and $d.Message -like '*did not pass*')
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha $other -HotfixEvidence $pass -LocalData $ld
    Check 'evidence for another SHA: refused' (-not $d.Allowed)
    $refused = HotfixFolder '20261023T052656Z-fee655e6-decisions' '[hotfix-check] REFUSED: this change waits for 15:45 IST and the full gate:'
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha $sha -HotfixEvidence $refused -LocalData $ld
    Check 'a REFUSED hotfix check (the 10:56 run): refused' (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha $sha -HotfixEvidence ('/mnt/' + $pass.Substring(0, 1).ToLower() + '/' + ($pass.Substring(3) -replace '\\', '/')) -LocalData $ld
    Check 'a WSL /mnt/ evidence path is read on Windows' ($d.Allowed)
    $d = Get-MmInSessionDecision -Service @('decisions', 'web') -FullSha $sha -HotfixEvidence $pass -LocalData $ld
    Check 'two services: refused' (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha '' -HotfixEvidence $pass -LocalData $ld
    Check 'unknown commit: refused' (-not $d.Allowed)
    Set-Content -LiteralPath (Join-Path $ld 'deploy-smoke\good-history.txt') -Value @('bbbbbbbb', '11112222') -Encoding ascii
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha $other -ReuseImages -LocalData $ld
    Check 'reuse rollback to a smoke-passed commit: allowed as rollback' ($d.Allowed -and $d.Lane -eq 'rollback')
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha $other -LocalData $ld
    Check 'a good commit rebuilt (no -ReuseImages): refused' (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @('decisions') -FullSha $sha -ReuseImages -LocalData $ld
    Check 'reuse of a commit that never passed a smoke: refused' (-not $d.Allowed)
    $d = Get-MmInSessionDecision -Service @() -FullSha $sha -AllowInSession -LocalData $ld
    Check '-AllowInSession without a reason: refused' (-not $d.Allowed -and $d.Message -like '*-Reason*')
    $d = Get-MmInSessionDecision -Service @() -FullSha $sha -AllowInSession -Reason "owner: web down`tat 11:00" -LocalData $ld
    Check '-AllowInSession with a reason: allowed, reason kept on one cell' ($d.Allowed -and $d.Lane -eq 'allow-in-session' -and $d.Evidence -eq 'reason: owner: web down at 11:00')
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
        "2026-10-23T05:26:58Z`tfee655e6`tdecisions`tffae037f`tREFUSED`t2s`t/mnt/x/none",
        "2026-10-23T05:30:00Z`tfee655e6`tdecisions`tffae037f`tPASSED`t200s`t$pass") -Encoding ascii
    $e = Get-MmDeployEvidence -LocalData $ld -FullSha $sha -Service 'decisions'
    Check 'one service with a passed hotfix check: allowed as hotfix-checked' ($e.Allowed -and $e.Lane -eq 'hotfix-checked' -and $e.Evidence -eq $pass)
    Check 'a passed hotfix check of decisions does not allow web' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha $sha -Service 'web').Allowed)
    Check 'a passed hotfix check does not allow the whole stack' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha $sha).Allowed)
    Check 'an unknown commit: refused' (-not (Get-MmDeployEvidence -LocalData $ld -FullSha '' -Ref 'nope').Allowed)

    # T-1488: the one record, every column on one line
    Add-MmDeployRecord -LocalData $ld -Sha 'fee655e6' -Services 'decisions' -Outcome 'DEPLOYED, smoke passed' -Folder 'd:/x' -Lane 'hotfix' -Evidence "a`tb"
    Add-MmDeployRecord -LocalData $ld -Sha 'ffae037f' -Outcome 'ROLLBACK after fee655e6' -Lane 'auto-rollback' -Evidence 'good: last-good.txt'
    $rows = @(Get-Content -LiteralPath (Join-Path $ld 'deploy-smoke\deploy-log.tsv'))
    $c0 = $rows[0] -split "`t"; $c1 = $rows[1] -split "`t"
    Check 'deploy-log.tsv: 7 columns with lane and evidence' ($rows.Count -eq 2 -and $c0.Count -eq 7 -and $c0[5] -eq 'hotfix' -and $c0[6] -eq 'a b')
    Check 'deploy-log.tsv: no service means all' ($c1[2] -eq 'all' -and $c1[5] -eq 'auto-rollback')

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
    $r = Mm @('deploy', $head, 'decisions', '-NoGate', 'weekend: targeted tests passed')
    Check 'mm deploy -NoGate with a reason: allowed as no-gate' ($r.Code -eq 0 -and $r.Out -like '*evidence OK (no-gate: reason: weekend*')
    New-Item -ItemType Directory -Force -Path (Join-Path $mmLd "gate-logs\$h8") | Out-Null
    Set-Content -LiteralPath (Join-Path $mmLd "gate-logs\$h8\gate-$h8.log") -Value @("RELEASE GATE PASSED for $h8 - safe to push develop and main.", 'EXIT=0') -Encoding ascii
    $r = Mm @('deploy', $head)
    Check 'mm deploy HEAD with its passed gate log: allowed as gate' ($r.Code -eq 0 -and $r.Out -like '*evidence OK (gate:*')
    $r = Mm @('rollback', $head, 'decisions')
    Check 'mm rollback to a commit that never passed a smoke: exit 2' ($r.Code -eq 2 -and $r.Out -like '*not a smoke-passed commit*')
    Set-Content -LiteralPath (Join-Path $mmLd 'deploy-smoke\good-history.txt') -Value @($h8) -Encoding ascii
    $r = Mm @('rollback', $head, 'decisions')
    Check 'mm rollback to a smoke-passed commit: allowed' ($r.Code -eq 0 -and $r.Out -like '*evidence OK (rollback*')
} finally {
    Remove-Item -LiteralPath $ld -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Output "deploy evidence: $bad case(s) wrong"; exit 1 }
Write-Output 'deploy evidence: PASSED'
