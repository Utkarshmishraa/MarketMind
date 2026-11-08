"""T-478 (UD-7a): .env files are ignored at any depth; *.example templates stay tracked.

T-3267: the release gate tests an exported copy (git archive) that is not a repository, and check-ignore needs one, so
each check runs in a fresh temporary repository holding the tree's own .gitignore files on the path to the file
(the only ones git consults for it): the same answer in a work tree and in the gate's copy, never skipped."""
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment


def ignored(path: str, tmp_path: Path) -> bool:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    rel = PurePosixPath(path)
    for folder in [PurePosixPath(".")] + list(reversed(rel.parents))[1:]:
        src = ROOT / folder / ".gitignore"
        if src.is_file():
            (repo / folder).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, repo / folder / ".gitignore")
    assert (repo / ".gitignore").is_file(), "the tree has no root .gitignore"
    return subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", "--no-index", path],
                          capture_output=True).returncode == 0


@pytest.mark.parametrize("path", ["deploy/.env", ".env", "core/server/.env.local", "ai/.env.production"])
def test_secret_files_are_ignored(path, tmp_path):
    assert ignored(path, tmp_path), path


@pytest.mark.parametrize("path", ["deploy/x.env.example", "core/ideas/.env.example"])
def test_templates_are_not_ignored(path, tmp_path):
    assert not ignored(path, tmp_path), path
