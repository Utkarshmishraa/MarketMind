"""Supervised bug-fix trial (category `simple-bugfix`) on synthetic fixture repositories.

Each case is a tiny repo with a bug and its tests. Qwen proposes a patch through the propose-only
agent loop; the objective validator applies it to a temp copy and runs the fixture's own tests.
Running those tests executes our own synthetic code on the host with an allowlisted environment and
no credentials present. That is only acceptable for these fixtures: real project execution stays
denied until isolation is proven (docs/security/SECRETBROKER_DESIGN.md).
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from aiad.context.repository import RepositoryIndex
from aiad.core.agent import Check, ProposeResult, propose_patch
from aiad.security.env import build_child_env
from aiad.security.redact import redact

TASK_FILE = "TASK.txt"
PYTEST_ARGS = ["-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider"]


def load_case(case_dir: Path) -> tuple[str, dict[str, str]]:
    """Return (task text, files) for one fixture directory."""
    task = (case_dir / TASK_FILE).read_text(encoding="utf-8").strip()
    files = {
        p.relative_to(case_dir).as_posix(): p.read_bytes().decode("utf-8")
        for p in sorted(case_dir.rglob("*"))
        if p.is_file() and p.name != TASK_FILE and "__pycache__" not in p.parts
    }
    return task, files


def run_fixture_tests(files: dict[str, str], timeout: float = 60.0) -> list[str]:
    """Write `files` to a temp dir and run pytest there. Returns [] on success, else errors."""
    with tempfile.TemporaryDirectory(prefix="aiad-bugfix-") as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode("utf-8"))
        try:
            res = subprocess.run(
                [sys.executable, *PYTEST_ARGS], cwd=root, env=build_child_env(),
                capture_output=True, text=True, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired:
            return [f"tests did not finish within {timeout:.0f}s"]
        if res.returncode == 0:
            return []
        tail = redact((res.stdout + res.stderr).strip())[-700:]
        return [f"the fixture tests still fail:\n{tail}"]


def make_check(files: dict[str, str]) -> Check:
    def check(new_sources: dict[str, str]) -> list[str]:
        return run_fixture_tests({**files, **new_sources})

    return check


def run_case(case_dir: Path, conn, **kw) -> ProposeResult:
    task, files = load_case(case_dir)
    with tempfile.TemporaryDirectory(prefix="aiad-case-") as tmp:
        repo = Path(tmp) / "repo"
        for rel, text in files.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode("utf-8"))
        index = RepositoryIndex(Path(tmp) / "index")
        try:
            project = index.attach(repo)
            index.index(project.project_id)
            return propose_patch(
                task, index, project.project_id, conn, check=make_check(files), **kw
            )
        finally:
            index.close()
