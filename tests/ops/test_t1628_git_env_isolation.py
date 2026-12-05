"""T-1628: tests and fixture scripts that run git can never write the real repository's .git/config again.

25 Oct 2026 the SHARED D:\\MarketMind\\.git\\config got `core.worktree = /mnt/d/MarketMind/.claude/worktrees/agent-...`
and `[user] Fixture <fixture@example.invalid>`: tests ran in WSL with GIT_DIR / GIT_WORK_TREE exported (Linux git
cannot read a Windows worktree's `gitdir: D:/...` pointer), git obeys them over `-C <tmp>`, so a test's
fixture `git -C <tmp> init` re-initialised the real repository (core.worktree = GIT_WORK_TREE) and its
`git -C <tmp> config user.*` wrote the real [user].

1. every ops test that creates a git repository uses the `git_sandbox` fixture (tests/ops/conftest.py strips GIT_* for
   the whole session too), and every fixture script builds its environment with scripts/git_env.py;
2. those tests and scripts, run with GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE / GIT_COMMON_DIR pointing at a decoy
   repository, leave the decoy's .git byte-identical;
3. the gate's read-only check (scripts/git_env.py snapshot/verify, called by scripts/release-gate.sh, so every precheck)
   fails on a core.worktree or a changed [user]."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "tests" / "ops"
HELPER = ROOT / "scripts" / "git_env.py"
GIT_INIT = re.compile(r"""["']init["']|\bgit init\b""")


def _writers() -> list[Path]:
    return sorted(p for p in OPS.glob("test_*.py")
                  if p.name != Path(__file__).name and GIT_INIT.search(p.read_text(encoding="utf-8"))
                  and "git" in p.read_text(encoding="utf-8"))


def _git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def _digest(folder: Path) -> dict:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture
def decoy(tmp_path):
    """A repository shaped like the real one: worktreeConfig on, an owner identity, an agent worktree folder inside."""
    repo = tmp_path / "decoy"
    repo.mkdir()
    _git("init", "-q", "-b", "main", cwd=repo)
    _git("config", "extensions.worktreeConfig", "true", cwd=repo)
    _git("config", "user.name", "Owner", cwd=repo)
    _git("config", "user.email", "owner@example.invalid", cwd=repo)
    _git("commit", "-q", "--allow-empty", "-m", "base", cwd=repo)
    tree = repo / ".claude" / "worktrees" / "agent-decoy"
    tree.mkdir(parents=True)
    git_dir = repo / ".git"
    env = {**os.environ, "GIT_DIR": str(git_dir), "GIT_WORK_TREE": str(tree), "GIT_COMMON_DIR": str(git_dir),
           "GIT_INDEX_FILE": str(git_dir / "index")}
    env.pop("MARKETMIND_GUARD_GIT_CONFIG", None)
    env.pop("MM_LOCAL_DATA", None)   # keep generated status checks independent of the live checkout
    env.pop("MM_ARCH_DIFF", None)   # MM_ARCH_DIFF is the gate's own branch record (T-3267); a fixture tree has no arch_docs_check.py, so it is not passed on
    return {"git_dir": git_dir, "config": (git_dir / "config").read_bytes(), "digest": _digest(git_dir), "env": env}


def test_every_git_writer_uses_the_one_sandbox_helper():
    writers = _writers()
    assert any(p.name == "test_t1625_status_dates.py" for p in writers), "the writer scan found no git-init test"
    missing = [p.name for p in writers if 'usefixtures("git_sandbox")' not in p.read_text(encoding="utf-8")]
    assert not missing, f"tests that create git repositories without the git_sandbox fixture: {missing}"
    # one helper, no copies: nobody else filters GIT_* variables in Python
    copies = [p.relative_to(ROOT).as_posix() for p in list(OPS.glob("*.py")) + list((ROOT / "scripts").glob("*.py"))
              if p not in (HELPER, Path(__file__)) and re.search(r"""startswith\(\s*["']GIT_""", p.read_text(encoding="utf-8"))]
    assert not copies, f"GIT_* filtering copied outside scripts/git_env.py: {copies}"


def test_strip_and_sandbox_remove_every_redirect(tmp_path):
    spec = importlib.util.spec_from_file_location("git_env_t1628", HELPER)
    git_env = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(git_env)
    base = {"PATH": "/bin", "HOME": "/root", "GIT_DIR": "x", "GIT_WORK_TREE": "y", "GIT_INDEX_FILE": "z",
            "GIT_COMMON_DIR": "w", "GIT_CONFIG_GLOBAL": "/root/.gitconfig", "git_dir": "lower"}
    assert git_env.strip_git_env(base) == {"PATH": "/bin", "HOME": "/root"}
    env = git_env.sandbox_git_env(tmp_path / "home", base)
    assert env["HOME"] == str(tmp_path / "home") and env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_CONFIG_GLOBAL"] == str(tmp_path / "home" / ".gitconfig")
    assert not {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"} & set(env)


def test_git_writers_leave_an_inherited_git_dir_untouched(decoy, tmp_path):
    writers = [str(p) for p in _writers()]
    # T-4078 (4): not the loaded-machine lane test of test_t4049: it starts CPU hogs and judges wall time, so run nested
    # inside this test (itself beside other suites) it tripped under load; it is a timing test and runs alone in the gate
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-x",
                          "-k", "not a_real_lane_on_a_loaded_machine", *writers],
                         cwd=tmp_path, env=decoy["env"], capture_output=True, text=True, timeout=900)
    # T-2579: the inner run's failure lines first (the gate log keeps the E lines of this assertion), then its tail
    why = [x for x in run.stdout.splitlines() if x.startswith(("FAILED ", "ERROR ", "E  "))]
    assert run.returncode == 0, "\n".join(why[:40]) + "\n--- inner run tail:\n" + run.stdout[-3000:] + run.stderr[-2000:]
    assert (decoy["git_dir"] / "config").read_bytes() == decoy["config"], "a git run wrote the inherited GIT_DIR's config"
    assert _digest(decoy["git_dir"]) == decoy["digest"], "a git run changed the inherited GIT_DIR"


def _guard(*args, env=None):
    return subprocess.run([sys.executable, str(HELPER), *args], capture_output=True, text=True, env=env)


def test_gate_check_fails_on_core_worktree_or_another_user(decoy):
    repo = decoy["git_dir"].parent
    env = {k: v for k, v in decoy["env"].items() if not k.startswith(("GIT_DIR", "GIT_WORK", "GIT_INDEX", "GIT_COMMON"))}
    snap = _guard("snapshot", str(repo), env=env)
    assert snap.returncode == 0, snap.stderr
    before = json.loads(snap.stdout)
    assert before["user.email"] == ["owner@example.invalid"] and before["core.worktree"] == []
    assert _guard("verify", str(repo), snap.stdout, env=env).returncode == 0
    _git("config", "user.email", "fixture@example.invalid", cwd=repo)
    bad = _guard("verify", str(repo), snap.stdout, env=env)
    assert bad.returncode == 1 and "user.email changed" in bad.stdout
    _git("config", "user.email", "owner@example.invalid", cwd=repo)
    _git("config", "core.worktree", "/mnt/d/MarketMind/.claude/worktrees/agent-x", cwd=repo)
    bad = _guard("verify", str(repo), snap.stdout, env=env)
    assert bad.returncode == 1 and "core.worktree" in bad.stdout
    # read-only: the check never repairs (the owner removes the line by hand)
    assert "agent-x" in (repo / ".git" / "config").read_text(encoding="utf-8")
    # a disposable copy guards the real config named by MARKETMIND_GUARD_GIT_CONFIG
    snap2 = _guard("snapshot", str(repo), env={**env, "MARKETMIND_GUARD_GIT_CONFIG": str(repo / ".git" / "config")})
    assert json.loads(snap2.stdout)["core.worktree"] == ["/mnt/d/MarketMind/.claude/worktrees/agent-x"]


def test_gate_check_reads_the_config_from_under_a_broken_git_file_and_fails_closed(decoy, tmp_path):
    """WSL has a stray 1-byte /.git: `git config --file` run from /var/tmp died "invalid gitfile format" and the
    snapshot read no user, so a changed [user] could never be seen (passed under /dev/shm, another filesystem)."""
    repo = decoy["git_dir"].parent
    env = {k: v for k, v in decoy["env"].items() if not k.startswith(("GIT_DIR", "GIT_WORK", "GIT_INDEX", "GIT_COMMON"))}
    broken = tmp_path / "broken"
    (broken / "sub").mkdir(parents=True)
    (broken / ".git").write_text("\n")
    snap = subprocess.run([sys.executable, str(HELPER), "snapshot", str(repo)], cwd=broken / "sub",
                          capture_output=True, text=True, env=env)
    assert snap.returncode == 0, snap.stderr
    assert json.loads(snap.stdout)["user.email"] == ["owner@example.invalid"]
    for missing in (tmp_path / "no-such-config", tmp_path):   # absent, or a directory: an error, never "no values"
        bad = _guard("snapshot", str(repo), env={**env, "MARKETMIND_GUARD_GIT_CONFIG": str(missing)})
        assert bad.returncode != 0 and "not a readable file" in (bad.stdout + bad.stderr)


def test_gate_and_validation_bridge_run_the_check():
    gate = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
    snap = gate.index('scripts/git_env.py" snapshot "$REPO"')
    first_suite = gate.index("T_START=$(date +%s)")
    verify = gate.index('scripts/git_env.py" verify "$REPO"')
    verdict = gate.index("# ---------------------------------------------------------------- verdict")
    assert snap < first_suite < verdict < verify, "snapshot before the suites, verify in the verdict"
    assert 'failed+=("shared-git-config")' in gate
    bridge = (ROOT / "scripts" / "collaboration-wsl-check.sh").read_text(encoding="utf-8")
    assert bridge.index("GIT_*) unset") < bridge.index('git init -q "$work"')
    assert 'MARKETMIND_GUARD_GIT_CONFIG="$(cd "$objects/.." && pwd)/config"' in bridge


def test_the_nested_run_leaves_out_the_loaded_lane_test_and_that_test_still_exists():
    # T-4078 (4): the exclusion names a real test (a rename must not silently put the CPU hogs back into the nested run)
    assert "def test_a_real_lane_on_a_loaded_machine" in (OPS / "test_t4049_precheck_and_budget.py").read_text(encoding="utf-8")
    assert '"not a_real_lane_on_a_loaded_machine"' in Path(__file__).read_text(encoding="utf-8")
