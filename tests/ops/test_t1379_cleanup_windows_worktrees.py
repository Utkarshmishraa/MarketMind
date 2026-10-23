"""T-1379: scripts/cleanup-check.sh, run in WSL by precheck, listed Codex's native Windows worktrees (gitdir file
`C:/Users/.../.git`) as stale and told the agent to prune them, which would delete valid records. A record is stale
only when its folder is missing on BOTH sides (as written, and with the drive mapped under CLEANUP_WIN_MOUNT)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment

ROOT = Path(__file__).resolve().parents[2]
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True).stdout


def repo(tmp_path):
    work = tmp_path / "repo"
    (work / "scripts").mkdir(parents=True)
    run(GIT + ["init", "-q", "-b", "main"], work)
    shutil.copy(ROOT / "scripts" / "cleanup-check.sh", work / "scripts" / "cleanup-check.sh")
    (work / "f.txt").write_text("x")
    run(GIT + ["add", "f.txt"], work)
    run(GIT + ["commit", "-q", "-m", "x"], work)
    return work


def record(work, name, gitdir):
    folder = work / ".git" / "worktrees" / name
    folder.mkdir(parents=True)
    (folder / "gitdir").write_text(gitdir + "\n")
    (folder / "HEAD").write_text("ref: refs/heads/main\n")
    (folder / "commondir").write_text("../..\n")


def check(work, mount):
    out = subprocess.run(["bash", "scripts/cleanup-check.sh"], cwd=work, capture_output=True, text=True,
                         env={**__import__("os").environ, "CLEANUP_WIN_MOUNT": str(mount)})
    return out.stdout + out.stderr


def test_a_windows_worktree_that_exists_on_the_windows_side_is_not_stale_but_a_missing_one_is(tmp_path):
    work = repo(tmp_path)
    mount = tmp_path / "mnt"
    (mount / "q" / "codex" / "wt1").mkdir(parents=True)
    (mount / "q" / "codex" / "wt1" / ".git").write_text("gitdir: x")
    record(work, "alive", "Q:/codex/wt1/.git")        # Codex's live worktree: exists as /mnt/q/... only
    record(work, "gone", "Q:/codex/removed/.git")      # missing on both sides: real debris
    out = check(work, mount)
    assert "worktrees/gone" in out
    assert "worktrees/alive" not in out
