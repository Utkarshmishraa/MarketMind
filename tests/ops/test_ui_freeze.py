"""T-1395 (owner 22 Oct 2026 ~20:50: "Approve the Recommended layout as in the mockup; freeze it and start building"):
the UI token / layout / performance-budget config and its generator are FROZEN.

1. mia/config/ui/FROZEN.sha256 holds the sha256 of tokens.json, layout.json, perf-budget.json and scripts/ui_tokens.py;
   a change to any of them fails here until FROZEN.sha256 is rewritten (`python scripts/ui_tokens.py --freeze`).
2. Every commit that touched mia/config/ui/ or scripts/ui_tokens.py carries "UI-CHANGE approved by owner (T-xxxx)" in
   its message (git history; .githooks/commit-msg rejects such a commit before it is made).
3. The hook itself: blocks a commit touching the frozen paths without the phrase, allows it with the phrase, and
   ignores commits that do not touch them.
Never weaken this to make a change pass: get the owner's approval and write it in the commit and the ticket."""
from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment
ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("ui_tokens", ROOT / "scripts" / "ui_tokens.py")
ui_tokens = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ui_tokens)
HOOK = ROOT / ".githooks" / "commit-msg"
PHRASE = re.compile(r"UI-CHANGE approved by owner \(T-\d+\)")
FROZEN_PATHS = ("mia/config/ui", "scripts/ui_tokens.py")


def _git(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "safe.directory=*", *args], cwd=cwd, capture_output=True, text=True)


def test_frozen_hashes_match_the_ui_config():
    frozen = (ROOT / ui_tokens.FROZEN).read_bytes().decode("utf-8").replace("\r\n", "\n")
    listed = [line.split("  ", 1)[1] for line in frozen.splitlines() if line.strip()]
    assert listed == list(ui_tokens.FROZEN_INPUTS), "FROZEN.sha256 must list exactly the frozen inputs"
    assert frozen == ui_tokens.render_frozen(), (
        "the frozen UI config changed (mia/config/ui/*.json or scripts/ui_tokens.py). Only with the owner's approval: "
        "run python scripts/ui_tokens.py --freeze and commit with 'UI-CHANGE approved by owner (T-xxxx)'")


def test_every_commit_that_changed_the_frozen_config_names_the_owner_approval():
    if shutil.which("git") is None or _git("rev-parse", "--git-dir").returncode != 0:
        pytest.skip("no git checkout here; the commit-msg hook guards commits")
    log = _git("log", "--no-merges", "--format=%H%x1f%B%x1e", "--", *FROZEN_PATHS)
    assert log.returncode == 0, log.stderr
    bad = []
    for entry in filter(str.strip, log.stdout.split("\x1e")):
        sha, body = entry.strip().split("\x1f", 1)
        if not PHRASE.search(body):
            bad.append(f"{sha[:10]} {body.strip().splitlines()[0][:80] if body.strip() else ''}")
    assert not bad, "commits changed the frozen UI config without 'UI-CHANGE approved by owner (T-xxxx)':\n" + "\n".join(bad)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    if shutil.which("git") is None or shutil.which("sh") is None:
        pytest.skip("git and sh are needed to run the hook")
    _git("init", "-q", cwd=tmp_path)
    _git("config", "user.email", "test@example.invalid", cwd=tmp_path)
    _git("config", "user.name", "freeze test", cwd=tmp_path)
    return tmp_path


def _hook(repo: Path, staged: str, message: str) -> subprocess.CompletedProcess:
    path = repo / staged
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n", encoding="utf-8")
    assert _git("add", staged, cwd=repo).returncode == 0
    msg = repo / "MSG"
    msg.write_text(message, encoding="utf-8")
    hook = HOOK.read_bytes().replace(b"\r\n", b"\n")
    (repo / "commit-msg").write_bytes(hook)
    return subprocess.run(["sh", str(repo / "commit-msg"), str(msg)], cwd=repo, capture_output=True, text=True)


def test_hook_blocks_a_frozen_config_change_without_the_owner_phrase(repo):
    result = _hook(repo, "mia/config/ui/layout.json", "tweak the rail width\n")
    assert result.returncode == 1
    assert "BLOCKED" in result.stdout and "mia/config/ui/layout.json" in result.stdout


def test_hook_blocks_a_generator_change_without_the_owner_phrase(repo):
    assert _hook(repo, "scripts/ui_tokens.py", "refactor\n").returncode == 1


def test_hook_allows_the_change_with_the_owner_phrase(repo):
    result = _hook(repo, "mia/config/ui/layout.json", "feat: wider rail\n\nUI-CHANGE approved by owner (T-1394)\n")
    assert result.returncode == 0, result.stdout


def test_hook_ignores_commits_outside_the_frozen_paths(repo):
    assert _hook(repo, "mia/web/app/page.jsx", "fix: page\n").returncode == 0


def test_hook_does_not_accept_a_phrase_without_a_ticket(repo):
    assert _hook(repo, "mia/config/ui/tokens.json", "UI-CHANGE approved by owner\n").returncode == 1
