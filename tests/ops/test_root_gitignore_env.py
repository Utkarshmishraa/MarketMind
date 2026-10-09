"""T-478 (UD-7a): .env files are ignored at any depth; *.example templates stay tracked."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def ignored(path: str) -> bool:
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "check-ignore", "-q", "--no-index", path],
                          capture_output=True).returncode == 0


@pytest.mark.parametrize("path", ["deploy/.env", ".env", "mia/athena/app/ai/.env.local", "mia/deploy/env/kite.env",
                                  "aiad/.env.production"])
def test_secret_files_are_ignored(path):
    assert ignored(path), path


@pytest.mark.parametrize("path", ["deploy/x.env.example", "mia/orchestrator/.env.example",
                                  "mia/deploy/env/orchestrator.env.example"])
def test_templates_are_not_ignored(path):
    assert not ignored(path), path
