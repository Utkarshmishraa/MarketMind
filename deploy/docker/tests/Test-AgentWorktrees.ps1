#Requires -Version 5.1
# T-1571: finished agent worktrees are removed with Windows git, on a throwaway fixture repo under %TEMP% (never the
# real repo: every GIT_* variable is cleared first, T-1628, except the sandbox's own GIT_CONFIG_GLOBAL /
# GIT_CONFIG_NOSYSTEM that tests/ops/test_t1571_agent_worktrees.py passes in from scripts/git_env.py sandbox_git_env).
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-AgentWorktrees.ps1
$ErrorActionPreference = 'Continue'
$dockerDir = Split-Path $PSScriptRoot -Parent
. (Join-Path $dockerDir 'AgentWorktrees.ps1')
Get-ChildItem Env: | Where-Object { $_.Name -like 'GIT_*' -and $_.Name -notin @('GIT_CONFIG_GLOBAL', 'GIT_CONFIG_NOSYSTEM') } | ForEach-Object { Remove-Item -LiteralPath "Env:$($_.Name)" }
$bad = 0
function Check([string]$name, [bool]$ok) { if (-not $ok) { $script:bad++ }; Write-Output ("{0} {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $name) }
function G { & git -c user.name=t -c user.email=t@example.invalid -c core.autocrlf=false @args 2>&1 | Out-Null }

$repo = Join-Path $env:TEMP ("mm-t1571-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $repo | Out-Null
try {
    G -C $repo init -q -b main
    Set-Content -LiteralPath (Join-Path $repo 'f.txt') -Value 'x' -Encoding ascii
    G -C $repo add f.txt; G -C $repo commit -q -m base; G -C $repo branch develop
    $wt = Join-Path $repo '.claude\worktrees'
    foreach ($n in 'merged', 'unmerged', 'dirty', 'fresh', 'locked-live', 'locked-dead') { G -C $repo worktree add -q -b "wt-$n" (Join-Path $wt $n) develop }
    G -C $repo worktree add -q -b codex (Join-Path $repo '.worktrees\codex') develop       # not an agent worktree
    G -C (Join-Path $wt 'unmerged') commit -q --allow-empty -m 'not in develop'
    Set-Content -LiteralPath (Join-Path $wt 'dirty\new.txt') -Value 'y' -Encoding ascii
    New-Item -ItemType Directory -Path (Join-Path $wt 'orphan') | Out-Null                 # a folder git does not know
    G -C $repo worktree lock --reason "claude agent locked-live (pid $PID)" (Join-Path $wt 'locked-live')
    G -C $repo worktree lock --reason 'claude agent locked-dead (pid 999999)' (Join-Path $wt 'locked-dead')
    # everything idle 3 h, except 'fresh'
    $old = (Get-Date).AddHours(-3)
    foreach ($n in 'merged', 'unmerged', 'dirty', 'locked-live', 'locked-dead') {
        $admin = Join-Path $repo ".git\worktrees\$n"
        foreach ($f in @(Get-ChildItem -LiteralPath (Join-Path $wt $n) -Force) + @(Get-ChildItem -LiteralPath $admin -Recurse -Force -File)) { $f.LastWriteTime = $old }
    }

    $rows = @(Get-MmAgentWorktrees -Repo $repo -Base develop -IdleHours 2)
    $by = @{}; foreach ($r in $rows) { $by[(Split-Path $r.Path -Leaf)] = $r }
    Check 'only .claude\worktrees entries are listed (codex worktree elsewhere is not)' (-not $by.ContainsKey('codex') -and $rows.Count -eq 7)
    Check 'merged + clean + idle: removed' ($by['merged'].Remove)
    Check 'not merged into develop: kept' (-not $by['unmerged'].Remove -and $by['unmerged'].Why -like 'not merged*')
    Check 'untracked file: kept' (-not $by['dirty'].Remove -and $by['dirty'].Why -like 'has changes*')
    Check 'active within 2 h: kept' (-not $by['fresh'].Remove -and $by['fresh'].Why -like 'active*')
    Check 'locked by a running process: kept' (-not $by['locked-live'].Remove -and $by['locked-live'].Why -like 'locked:*')
    Check 'locked by a process that ended: removed' ($by['locked-dead'].Remove)
    Check 'unregistered folder: listed, left alone' (-not $by['orphan'].Remove -and $by['orphan'].Why -like 'not a registered*')

    $dry = Remove-MmAgentWorktrees -Repo $repo -IdleHours 2 -DryRun 6>$null
    Check 'dry run: reports 2 and removes nothing' ($dry -eq 'agent worktrees: would remove 2 of 7' -and (Test-Path (Join-Path $wt 'merged')))

    $line = Remove-MmAgentWorktrees -Repo $repo -IdleHours 2 6>$null
    Check 'run: the two candidates are gone' ($line -like 'agent worktrees: removed 2 of 2 candidate(s)*' -and -not (Test-Path (Join-Path $wt 'merged')) -and -not (Test-Path (Join-Path $wt 'locked-dead')))
    $left = @(& git -C $repo worktree list --porcelain | Where-Object { $_ -like 'worktree *' })
    Check 'run: git records pruned, the rest stay' ($left.Count -eq 6 -and (Test-Path (Join-Path $wt 'dirty\new.txt')) -and (Test-Path (Join-Path $wt 'orphan')))
    Check 'run: branches are kept' (@(& git -C $repo branch --list 'wt-merged').Count -eq 1)
} finally {
    G -C $repo worktree unlock (Join-Path $repo '.claude\worktrees\locked-live')
    Remove-Item -LiteralPath $repo -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Output "FAILED: $bad check(s)"; exit 1 }
Write-Output 'PASSED'
exit 0
