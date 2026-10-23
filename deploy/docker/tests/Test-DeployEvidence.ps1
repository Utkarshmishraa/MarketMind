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
} finally {
    Remove-Item -LiteralPath $ld -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Output "deploy evidence: $bad case(s) wrong"; exit 1 }
Write-Output 'deploy evidence: PASSED'
