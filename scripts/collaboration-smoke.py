#!/usr/bin/env python3
"""Native OS smoke: temporary Git repositories only; no providers or services."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import git_env  # noqa: E402

spec = importlib.util.spec_from_file_location("collaboration", Path(__file__).with_name("collaboration.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

# T-1628: no inherited GIT_DIR / GIT_WORK_TREE, no real HOME or system config for the fixture repositories
git_home = tempfile.TemporaryDirectory(prefix="marketmind-git-home-")
sandbox = git_env.sandbox_git_env(git_home.name)
os.environ.clear()   # in place, so every git child of this process and of collaboration.py inherits only the sandbox
os.environ.update(sandbox)

with tempfile.TemporaryDirectory(prefix="marketmind-collaboration-") as folder:
    repo = Path(folder)
    assert repo.resolve().parent == Path(tempfile.gettempdir()).resolve()
    assert repo.name.startswith("marketmind-collaboration-")
    m.git(repo, "init", "-b", "main")
    m.git(repo, "config", "user.name", "Smoke fixture")
    m.git(repo, "config", "user.email", "fixture@example.invalid")
    (repo / ".gitignore").write_text(".collaboration/\n.worktrees/\n")
    m.git(repo, "add", "--", ".gitignore")
    m.git(repo, "commit", "-m", "fixture", "--", ".gitignore")
    c = m.Coordinator(repo)
    c.init("smoke", "HEAD")
    c.add("T-smoke", "smoke", "native fixture", "isolated checkpoint", ["code.txt"], tests=["test.py"])
    task = c.claim("codex")
    task = c.start("T-smoke", task["lease"])
    assert Path(task["worktree"]) != repo
    assert m.alive(os.getpid())
    with m.file_lock(c.state / "integration.lock"):
        try:
            c.freeze("smoke")
        except m.Refused:
            pass
        else:
            raise AssertionError("OS lock failed to exclude second writer")
    assert m.Coordinator(repo).task("T-smoke")["lease"] == task["lease"]
    c.fail("T-smoke", task["lease"], "controlled failure")
    c.retry("T-smoke")
    replacement = c.claim("claude")
    assert replacement["lease"] != task["lease"]
    c.freeze("smoke")
    print(json.dumps({"os": os.name, "result": "PASS", "checks": 6}))
git_home.cleanup()
