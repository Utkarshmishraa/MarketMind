"""T-1162 / T-1178 (owner, 21 Oct 2026): the WSL systemd runtime tier is retired. The services run in Docker
(deploy/docker/compose.yaml) and the one batch schedule is core/config/batches.yaml (the jobs container), so no systemd
unit, timer, target or tmpfiles template is tracked, and the WSL suite installer is gone."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
UNIT_FILE = re.compile(r"\.(service|service\.in|timer|target)$|\.conf\.in$")


def _tracked() -> list[str]:
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, timeout=60, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git not available")
    return out.stdout.splitlines()


def test_no_systemd_unit_files_are_tracked():
    units = sorted(p for p in _tracked() if UNIT_FILE.search(p))
    assert units == [], units


def test_the_wsl_suite_installer_and_unit_folders_are_gone():
    assert not (ROOT / "scripts" / "install-suite.sh").exists()
    assert not (ROOT / "deploy" / "systemd").exists() or not any((ROOT / "deploy" / "systemd").iterdir())
    # T-1203: the Session page reads the ban-list slots from core/config/batches.yaml, so the last timer is gone too
    mia_units = ROOT / "core" / "deploy" / "systemd"
    assert not mia_units.exists() or not any(mia_units.iterdir())
