import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment


ROOT = Path(__file__).resolve().parents[2]
GENERATOR = ROOT / "scripts" / "release-notes.sh"


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def commit(repo: Path, message: str, name: str) -> None:
    (repo / "change.txt").write_text(name, encoding="utf-8")
    git(repo, "add", "change.txt")
    git(repo, "commit", "-m", message)


def test_calver_release_note_lists_only_commits_since_previous_calver_tag(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "develop")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")
    commit(repo, "Older baseline", "baseline")
    git(repo, "tag", "2026.10.08-1")
    commit(repo, "Fix old behavior", "first")
    commit(repo, "Add current feature", "second")

    output = tmp_path / "2026.10.09-1.md"
    subprocess.run(["bash", str(GENERATOR), "2026.10.09-1", "HEAD", str(output)], cwd=repo, check=True)

    note = output.read_text(encoding="utf-8")
    assert "# MarketMind 2026.10.09-1" in note
    assert "Previous CalVer tag: 2026.10.08-1" in note
    assert "Fix old behavior" in note and "Add current feature" in note
    assert "Older baseline" not in note
