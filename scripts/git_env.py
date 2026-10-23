#!/usr/bin/env python3
"""The one place that builds the environment for git runs in tests and fixture scripts (T-1628).

25 Oct 2026: the SHARED D:\\MarketMind\\.git\\config got `core.worktree = /mnt/d/MarketMind/.claude/worktrees/agent-...`
and `[user] Fixture <fixture@example.invalid>`. Root cause: tests ran in WSL from a shell inside a Windows worktree with
GIT_DIR / GIT_WORK_TREE exported (Linux git cannot read the worktree's `gitdir: D:/...` pointer). Git obeys those
variables over `-C <dir>`, so tests/ops/test_collaboration.py's fixture `git -C <tmp> init` re-initialised the real
repository (writing core.worktree = GIT_WORK_TREE) and its `git -C <tmp> config user.*` wrote the real [user].

Library:
  strip_git_env(env)          a copy of env (default os.environ) without any GIT_* variable
  sandbox_git_env(home, env)  strip_git_env + HOME/XDG_CONFIG_HOME/GIT_CONFIG_GLOBAL in `home`, GIT_CONFIG_NOSYSTEM=1
CLI (read-only; scripts/release-gate.sh, so every precheck and gate):
  git_env.py snapshot <repo>              prints the shared config's core.worktree and user as one JSON line
  git_env.py verify <repo> <snapshot>     exit 1 when the shared config has a core.worktree or another user now
MARKETMIND_GUARD_GIT_CONFIG names the config file to guard when <repo> is a disposable copy
(scripts/collaboration-wsl-check.sh guards the real repository's config next to its objects)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def strip_git_env(env=None) -> dict:
    """Every GIT_* variable redirects git (GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE, GIT_COMMON_DIR, GIT_CONFIG_*...)."""
    return {k: v for k, v in (os.environ if env is None else env).items() if not k.upper().startswith("GIT_")}


def sandbox_git_env(home, env=None) -> dict:
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    clean = strip_git_env(env)
    clean.update(HOME=str(home), USERPROFILE=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                 GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(home / ".gitconfig"))
    return clean


def _config_file(repo) -> Path:
    override = os.environ.get("MARKETMIND_GUARD_GIT_CONFIG")
    if override:
        return Path(override)
    common = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(repo), "rev-parse", "--git-common-dir"],
                            capture_output=True, text=True, env=strip_git_env())
    if common.returncode != 0:
        raise SystemExit(f"git_env: {repo} is not a git checkout: {common.stderr.strip()[:200]}")
    path = Path(common.stdout.strip())
    return (path if path.is_absolute() else Path(repo) / path) / "config"


def snapshot(repo) -> dict:
    """Read-only: `git config --file` reads exactly that file. Fails CLOSED: an unreadable file or a git error is an
    error, never "no values" (a stray 1-byte /.git in WSL, dated 18 Oct, made `git config --file` die with "invalid gitfile
    format" from any cwd on the root filesystem, e.g. /var/tmp, and the snapshot silently read no user)."""
    cfg = Path(_config_file(repo)).resolve()
    if not cfg.is_file():
        raise SystemExit(f"git_env: shared git config {cfg} is not a readable file")

    def get(key):
        # cwd = the git dir itself, so git's repository discovery never walks up into a foreign or broken .git
        out = subprocess.run(["git", "config", "--file", str(cfg), "--get-all", key], cwd=cfg.parent,
                             capture_output=True, text=True, env=strip_git_env())
        if out.returncode not in (0, 1):   # 1 = the key is not set; anything else is a failed read
            raise SystemExit(f"git_env: cannot read {key} from {cfg}: {out.stderr.strip()[:300]}")
        return out.stdout.splitlines()

    return {"file": str(cfg), "core.worktree": get("core.worktree"),
            "user.name": get("user.name"), "user.email": get("user.email")}


def problems(before: dict, after: dict) -> list:
    bad = []
    if after["core.worktree"]:
        bad.append(f"{after['file']} has core.worktree = {after['core.worktree']} (a git run followed an inherited "
                   "GIT_DIR/GIT_WORK_TREE; remove the line by hand, never from a script)")
    for key in ("user.name", "user.email"):
        if after[key] != before[key]:
            bad.append(f"{after['file']} {key} changed during the run: {before[key]} -> {after[key]}")
    return bad


def main(argv) -> int:
    if len(argv) == 2 and argv[0] == "snapshot":
        print(json.dumps(snapshot(argv[1])))
        return 0
    if len(argv) == 3 and argv[0] == "verify":
        bad = problems(json.loads(argv[2]), snapshot(argv[1]))
        print("; ".join(bad) if bad else "shared git config unchanged (no core.worktree, same user)")
        return 1 if bad else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
