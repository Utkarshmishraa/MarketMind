"""T-1162 / T-1178 (owner, 21 Oct 2026): the WSL systemd runtime tier is retired. The services run in Docker
(deploy/docker/compose.yaml) and the one batch schedule is core/config/batches.yaml (the jobs container), so no systemd
unit, timer, target or tmpfiles template is tracked, and the WSL suite installer is gone."""
from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UNIT_FILE = re.compile(r"\.(service|service\.in|timer|target)$|\.conf\.in$")
# local state that is never source: dot folders (.git, .claude, .next, ...), installs, caches, the machine's data
NOT_SOURCE = {"node_modules", "local-data", "venv", "__pycache__", "site-packages"}


def _files() -> list[str]:
    """T-3267: every file of the tree, walked (the release gate checks a git archive copy, where `git ls-files` has no
    repository to read and the check was skipped)."""
    out = []
    for folder, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in NOT_SOURCE]
        rel = Path(folder).relative_to(ROOT).as_posix()
        out += [n if rel == "." else f"{rel}/{n}" for n in names]
    return out


def test_no_systemd_unit_files_are_tracked():
    units = sorted(p for p in _files() if UNIT_FILE.search(p))
    assert units == [], units


def test_the_wsl_suite_installer_and_unit_folders_are_gone():
    assert not (ROOT / "scripts" / "install-suite.sh").exists()
    assert not (ROOT / "deploy" / "systemd").exists() or not any((ROOT / "deploy" / "systemd").iterdir())
    # T-1203: the Session page reads the ban-list slots from core/config/batches.yaml, so the last timer is gone too
    mia_units = ROOT / "core" / "deploy" / "systemd"
    assert not mia_units.exists() or not any(mia_units.iterdir())
