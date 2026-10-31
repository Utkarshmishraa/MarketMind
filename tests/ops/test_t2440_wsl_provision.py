"""T-2440 (owner hand-over; COMMANDS.md known problem 21, MIGRATION_CHECKLIST, T-2297): core/scripts/bootstrap-wsl.sh
provisions a new machine's WSL test environment at the paths COMMANDS.md uses, on a released Python only. Its dry run
needs no root, says what it would do and changes nothing; a release-candidate interpreter is refused."""
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "core" / "scripts" / "bootstrap-wsl.sh"
TEXT = SCRIPT.read_text(encoding="utf-8")

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="bash script (WSL / Linux)")


def run(*args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=120)


def fake_python(tmp_path, micro, level):
    py = tmp_path / f"python-{micro}-{level}"
    py.write_text(f"#!/bin/sh\necho '3.11.{micro} {level}'\n", encoding="utf-8")
    py.chmod(py.stat().st_mode | stat.S_IEXEC)
    return py


def test_dry_run_reports_every_step_and_changes_nothing(tmp_path):
    target = tmp_path / "root"
    target.mkdir()
    out = run("--dry-run", "--root", str(target))
    assert out.returncode == 0, out.stdout + out.stderr
    text = out.stdout
    assert "DRY RUN" in text and "nothing was changed" in text
    # the paths docs/COMMANDS.md uses, under the test root; a fresh root needs both venvs and Node
    assert f"[WOULD] build the core venv {target}/opt/marketmind/mia/.venv (missing)" in text
    assert f"[WOULD] build the ai venv {target}/opt/marketmind/aiad/.venv (missing)" in text
    assert f"[WOULD] install Node v20.19.5" in text and f"{target}/opt/node" in text
    assert "core/requirements/runtime.lock.txt" in text and "ai/requirements/runtime.lock.txt" in text
    assert list(target.iterdir()) == []   # nothing created


def test_release_candidates_are_refused_and_releases_accepted(tmp_path):
    rc = run("--check-python", str(fake_python(tmp_path, 0, "candidate")))
    assert rc.returncode == 3 and "release candidates are refused" in rc.stdout
    final = run("--check-python", str(fake_python(tmp_path, 14, "final")))
    assert final.returncode == 0 and "released: 3.11.14 final" in final.stdout
    other = run("--check-python", str(tmp_path / "missing-python"))
    assert other.returncode == 3


def test_script_installs_a_released_python_and_never_the_shared_web_node_modules():
    assert "ppa:deadsnakes/ppa" in TEXT and 'fail "$SYS_PY is still not a released Python' in TEXT
    assert "node_modules" not in TEXT.replace("The web app's node_modules are never provisioned here", "")
    assert "SHASUMS256.txt" in TEXT and "sha256sum -c" in TEXT   # Node is checksum-verified
    for gone in ("systemctl", "useradd", "next build", "/opt/mia"):   # the retired WSL runtime and its checkout
        assert gone not in TEXT, gone
