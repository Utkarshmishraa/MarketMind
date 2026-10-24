"""T-1571 (live check 24 Oct on 387f5b60: .claude/worktrees still held 19 entries): the daily cleanup removes finished
agent worktrees (merged into develop, clean, idle > 2 h, not locked by a running agent) with WINDOWS git, lists what it
removes first, and never runs git from WSL (COMMANDS.md Known problem 19). The behaviour is
deploy/docker/tests/Test-AgentWorktrees.ps1 on a fixture repo under %TEMP%."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
CLEANUP = (DOCKER / "Daily-Cleanup.ps1").read_text(encoding="utf-8-sig")
MODULE = (DOCKER / "AgentWorktrees.ps1").read_text(encoding="utf-8-sig")
SCRATCH = (ROOT / "scripts" / "agent-scratch-cleanup.sh").read_text(encoding="utf-8")


def _code(text: str) -> str:
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def test_the_daily_cleanup_runs_it_from_windows_powershell():
    step = CLEANUP[CLEANUP.index("# 6. T-1571"):CLEANUP.index("$after = @{")]
    assert "Remove-MmAgentWorktrees -Repo $repo -Base develop -IdleHours 2 -DryRun:$DryRun" in step
    assert "wsl" not in _code(step).lower()


def test_no_git_in_the_wsl_scratch_script():
    assert not [l for l in _code(SCRATCH).splitlines() if "git " in l]


def test_removal_is_never_forced_and_is_followed_by_one_prune():
    code = _code(MODULE[MODULE.index("#>") + 2:])   # after the help block, which names --force
    assert "worktree remove $r.Path" in code and "--force" not in code and "worktree remove -f" not in code
    assert "worktree prune" in code
    assert code.index("would remove") < code.index("worktree remove")   # listed before anything is removed


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell.exe") or not shutil.which("git"),
                    reason="Windows PowerShell + git test")
@pytest.mark.usefixtures("git_sandbox")
def test_fixture_repo_behaviour(git_sandbox):
    env = git_sandbox   # T-1628: scripts/git_env.py sandbox (no GIT_* redirects, temp HOME + global config)
    out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                          str(DOCKER / "tests" / "Test-AgentWorktrees.ps1")],
                         capture_output=True, text=True, timeout=180, env=env)
    assert out.returncode == 0 and "PASSED" in out.stdout, out.stdout + out.stderr
