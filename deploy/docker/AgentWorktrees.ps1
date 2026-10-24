#Requires -Version 5.1
<#
.SYNOPSIS
  T-1571: finished agent worktrees under <repo>\.claude\worktrees (dot-source; Daily-Cleanup.ps1 step 6).

  Live check 24 Oct on 387f5b60: .claude\worktrees still held 19 entries after the cleanup, because
  agent-scratch-cleanup.sh runs in WSL and must never run git there (COMMANDS.md Known problem 19: WSL git inside a
  Windows worktree writes core.worktree=/mnt/... into the shared .git\config). This runs from WINDOWS git only.

  A worktree is removed only when ALL hold:
    - it is registered under <repo>\.claude\worktrees (Codex worktrees elsewhere are never candidates)
    - its HEAD commit is merged into -Base (default develop)
    - `git status --porcelain` is empty (no change, no untracked file)
    - idle longer than -IdleHours (default 2): the newest of its git index / HEAD log and its top-level entries
    - not locked by a process that is still running (Claude Code locks a live agent's worktree with its pid)
  Then `git worktree remove` (never --force; git refuses a dirty tree again) and one `git worktree prune`.
  Folders under .claude\worktrees that git does not know are listed, never deleted. Branches are kept.
#>

function Get-MmAgentWorktreeIdle([string]$path, [string]$adminDir) {
    $times = @()
    foreach ($f in @((Join-Path $adminDir 'index'), (Join-Path $adminDir 'logs\HEAD'), (Join-Path $adminDir 'HEAD'))) {
        if (Test-Path -LiteralPath $f) { $times += (Get-Item -LiteralPath $f -Force).LastWriteTime }
    }
    $times += @(Get-ChildItem -LiteralPath $path -Force -ErrorAction SilentlyContinue | ForEach-Object { $_.LastWriteTime })
    if (-not $times.Count) { return [TimeSpan]::MaxValue }
    return (Get-Date) - ($times | Sort-Object -Descending | Select-Object -First 1)
}

function Get-MmAgentWorktrees {
    <# One row per entry under <repo>\.claude\worktrees: Path, Branch, Remove (bool), Why. Changes nothing. #>
    param([Parameter(Mandatory)][string]$Repo, [string]$Base = 'develop', [double]$IdleHours = 2)
    $root = (Join-Path $Repo '.claude\worktrees')
    $norm = { param($p) ($p -replace '/', '\').TrimEnd('\').ToLowerInvariant() }
    $rootN = & $norm $root
    $rows = New-Object System.Collections.Generic.List[object]
    $entries = @(); $cur = $null
    foreach ($l in @(& git -C $Repo worktree list --porcelain 2>$null)) {
        if ($l -like 'worktree *') { $cur = @{ Path = $l.Substring(9); Head = ''; Branch = ''; Locked = $null; Prunable = $false }; $entries += $cur }
        elseif (-not $cur) { continue }
        elseif ($l -like 'HEAD *') { $cur.Head = $l.Substring(5) }
        elseif ($l -like 'branch *') { $cur.Branch = $l.Substring(7) -replace '^refs/heads/', '' }
        elseif ($l -eq 'locked' -or $l -like 'locked *') { $cur.Locked = if ($l.Length -gt 7) { $l.Substring(7) } else { '' } }
        elseif ($l -like 'prunable*') { $cur.Prunable = $true }
    }
    $known = @{}
    foreach ($e in $entries) {
        $pN = & $norm $e.Path
        if (-not $pN.StartsWith("$rootN\")) { continue }
        $known[$pN] = $true
        $row = [pscustomobject]@{ Path = ($e.Path -replace '/', '\'); Branch = $e.Branch; Locked = $e.Locked; Remove = $false; Why = '' }
        $rows.Add($row)
        if ($e.Prunable -or -not (Test-Path -LiteralPath $row.Path)) { $row.Why = 'folder missing (git worktree prune drops the record)'; continue }
        if ($null -ne $e.Locked) {
            $lockPid = if ($e.Locked -match '\(pid (\d+)\)') { [int]$Matches[1] } else { 0 }
            if (-not $lockPid -or (Get-Process -Id $lockPid -ErrorAction SilentlyContinue)) { $row.Why = "locked: $($e.Locked)"; continue }
        }
        & git -C $Repo merge-base --is-ancestor $e.Head $Base 2>$null
        if ($LASTEXITCODE -ne 0) { $row.Why = "not merged into $Base"; continue }
        # idle first: a status may refresh the index; --no-optional-locks keeps it from writing at all
        $admin = "$(& git -C $row.Path rev-parse --absolute-git-dir 2>$null)"
        $idle = Get-MmAgentWorktreeIdle $row.Path $admin
        if ($idle.TotalHours -lt $IdleHours) { $row.Why = ('active {0:0} min ago' -f $idle.TotalMinutes); continue }
        $status = @(& git --no-optional-locks -C $row.Path status --porcelain 2>$null)
        if ($LASTEXITCODE -ne 0) { $row.Why = 'git status failed'; continue }
        if ($status.Count) { $row.Why = 'has changes or untracked files'; continue }
        $row.Remove = $true
        $row.Why = ("merged into $Base, clean, idle {0:0.0} h" -f $idle.TotalHours)
    }
    if (Test-Path -LiteralPath $root) {
        foreach ($d in @(Get-ChildItem -LiteralPath $root -Directory -Force)) {
            if (-not $known.ContainsKey((& $norm $d.FullName))) {
                $rows.Add([pscustomobject]@{ Path = $d.FullName; Branch = ''; Locked = $null; Remove = $false; Why = 'not a registered worktree (left alone)' })
            }
        }
    }
    return $rows.ToArray()
}

function Remove-MmAgentWorktrees {
    <# Prints what it would remove FIRST, then removes (unless -DryRun) and prunes. Returns a one-line summary. #>
    param([Parameter(Mandatory)][string]$Repo, [string]$Base = 'develop', [double]$IdleHours = 2, [switch]$DryRun)
    $rows = @(Get-MmAgentWorktrees -Repo $Repo -Base $Base -IdleHours $IdleHours)
    $go = @($rows | Where-Object { $_.Remove })
    foreach ($r in $rows) { Write-Host ("  {0} {1} ({2})" -f $(if ($r.Remove) { 'would remove' } else { 'keep' }), $r.Path, $r.Why) }
    if ($DryRun) { return "agent worktrees: would remove $($go.Count) of $($rows.Count)" }
    $done = 0; $failed = @()
    foreach ($r in $go) {
        if ($null -ne $r.Locked) { & git -C $Repo worktree unlock $r.Path 2>&1 | Out-Null }   # the lock of a process that ended
        $out = & git -C $Repo worktree remove $r.Path 2>&1
        if ($LASTEXITCODE -eq 0) { $done++ } else { $failed += "$($r.Path): $(@($out) | Select-Object -Last 1)" }
    }
    & git -C $Repo worktree prune 2>&1 | Out-Null
    $line = "agent worktrees: removed $done of $($go.Count) candidate(s), $($rows.Count) entries checked"
    if ($failed) { $line = "WARN: $line; failed: $($failed -join '; ')" }
    return $line
}
