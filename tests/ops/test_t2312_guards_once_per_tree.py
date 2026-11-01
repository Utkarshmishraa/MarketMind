"""T-2312 (T-2308 review: the guards ran alone before every gate's tests, ~95 s of CPU, and again on the develop push of
the same tree): the guards run once per tree and beside the tests, a guard failure still fails, and the pre-push hook
accepts a release gate log that passed for the pushed commit's tree. Real scripts on throw-away trees and repositories."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

from gate_harness import BASH, LINUX, ROOT

linux = pytest.mark.skipif(not LINUX, reason="needs bash on Linux (the gate runs in WSL)")
IMPACT = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
HOOK = (ROOT / ".githooks" / "pre-push").read_text(encoding="utf-8")


def _tree(tmp_path, ok: bool):
    """A tree with the real guards.sh, its shard helper and manifest reader, and a one-test manifest."""
    t = tmp_path / "tree"
    for rel in ("scripts/guards.sh", "scripts/heavy-run.sh", "scripts/gate_shards.py", "tests/ops/architecture/source_scan.py"):
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, t / rel)
    (t / "tests" / "guards.txt").write_text("tests/test_g.py\n", encoding="utf-8")
    (t / "tests" / "test_g.py").write_text(f"def test_g():\n    assert {ok}\n", encoding="utf-8")
    return t


def _guards(tmp_path, tree, key: str):
    env = {**os.environ, "MIA_PY": sys.executable, "GATE_CACHE": str(tmp_path / "cache"), "GUARDS_JOBS": "1",
           "GUARDS_TREE_KEY": key, "TMPDIR": str(tmp_path)}
    return subprocess.run([BASH, str(tree / "scripts" / "guards.sh"), str(tree), "lbl"], capture_output=True,
                          text=True, env=env, timeout=300)


@linux
def test_a_tree_whose_guards_passed_is_not_checked_twice_and_a_failure_is_never_remembered(tmp_path):
    tree = _tree(tmp_path, ok=True)
    first = _guards(tmp_path, tree, "aaaa-1111")
    assert first.returncode == 0 and "GUARDS PASSED lbl" in first.stdout and "same tree" not in first.stdout
    assert (tmp_path / "cache" / "guards-passed" / "aaaa-1111").is_file()
    (tree / "tests" / "test_g.py").write_text("def test_g():\n    assert False\n", encoding="utf-8")
    again = _guards(tmp_path, tree, "aaaa-1111")                  # same key: the stamp answers, nothing runs
    assert again.returncode == 0 and "passed before on this tree" in again.stdout
    other = _guards(tmp_path, tree, "bbbb-2222")                  # another tree: it runs, and fails
    assert other.returncode == 1 and "GUARDS FAILED" in other.stdout
    assert not (tmp_path / "cache" / "guards-passed" / "bbbb-2222").exists()
    assert _guards(tmp_path, tree, "bbbb-2222").returncode == 1   # still checked: only a pass is remembered
    bad_key = _guards(tmp_path, tree, "../aaaa-1111")               # a key that is not a tree id is ignored
    assert bad_key.returncode == 1


def test_the_release_gate_queues_the_guards_with_the_tests_and_a_guard_failure_fails_it():
    guards_at = IMPACT.index('bash "$S/scripts/guards.sh" "$S"')
    assert IMPACT.rindex("queue guards", 0, guards_at) > IMPACT.index("queue() {")     # a job of the queue
    assert guards_at < IMPACT.index('hotfix_plan.py" impact')                        # started before the plan
    assert "GUARDS_TREE_KEY=" in IMPACT and 'rev-parse "$SHA^{tree}"' in IMPACT
    verdict = IMPACT[IMPACT.index("# ---- verdict: fail closed"):]
    assert 'for id in "${!LABEL[@]}"' in verdict and 'failed+=("${LABEL[$id]}")' in verdict   # guards are a LABEL
    dev = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")
    assert 'GUARDS_TREE_KEY="$guards_key"' in dev


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "one")
    return repo


def _log(repo, sha8, lines):
    d = repo / "local-data" / "gate-logs" / sha8
    d.mkdir(parents=True, exist_ok=True)
    (d / f"gate-{sha8}.log").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _passed(repo, sha):
    sh = shutil.which("sh") or BASH
    return subprocess.run([sh, str(ROOT / "scripts" / "tree-gate-passed.sh"), sha], cwd=repo, capture_output=True,
                          text=True, timeout=60)


@pytest.mark.skipif(shutil.which("git") is None or (shutil.which("sh") or BASH) is None, reason="needs git and sh")
@pytest.mark.usefixtures("git_sandbox")
def test_a_passed_gate_log_of_the_same_tree_lets_the_push_through(tmp_path):
    repo = _repo(tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    assert _passed(repo, head).returncode == 1                                     # no log yet
    _log(repo, head[:8], ["mode: change-impact gate", f"RELEASE GATE PASSED for {head[:8]} (x)", "EXIT=0", f"TREE={tree}"])
    r = _passed(repo, head)
    assert r.returncode == 0 and f"gate-{head[:8]}.log" in r.stdout
    _git(repo, "commit", "-q", "--amend", "-m", "same files, another commit")        # same tree, new sha
    assert _passed(repo, _git(repo, "rev-parse", "HEAD")).returncode == 0
    (repo / "a.txt").write_text("b\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "two")                                        # another tree
    assert _passed(repo, _git(repo, "rev-parse", "HEAD")).returncode == 1


@pytest.mark.skipif(shutil.which("git") is None or (shutil.which("sh") or BASH) is None, reason="needs git and sh")
@pytest.mark.usefixtures("git_sandbox")
def test_a_failed_or_unfinished_gate_of_the_tree_does_not(tmp_path):
    repo = _repo(tmp_path)
    head = _git(repo, "rev-parse", "HEAD")
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    _log(repo, head[:8], [f"RELEASE GATE FAILED for {head[:8]}: x", "EXIT=1", f"TREE={tree}"])
    assert _passed(repo, head).returncode == 1
    _log(repo, head[:8], [f"RELEASE GATE PASSED for {head[:8]} (x)", "EXIT=1", f"TREE={tree}"])
    assert _passed(repo, head).returncode == 1                                     # the run did not exit 0
    _log(repo, head[:8], [f"RELEASE GATE PASSED for {head[:8]} (x)", "EXIT=0"])      # no TREE= line: not this rule
    assert _passed(repo, head).returncode == 1


def test_the_hook_asks_before_any_gate_and_records_the_pass():
    loop = HOOK[HOOK.index('echo "$refs" | while read'):]
    check = loop.index('sh "$root/scripts/tree-gate-passed.sh" "$local_sha"')
    assert check < loop.index("gate impact-gate.sh") and check < loop.index("gate dev-gate.sh")
    assert 'echo "$local_sha" >> "$gitdir/release-gate-passed"; continue' in loop[check:check + 400]
