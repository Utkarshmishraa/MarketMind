"""T-1511 (23 Oct 2026): Windows memory reached 96 % while WSL itself used ~3 GB; the rest was page cache from test and
build runs that WSL returns to Windows slowly. scripts/wsl-run.sh (the one way to run a WSL script) drops the clean
page cache after every run and keeps the script's exit code."""
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "scripts" / "wsl-run.sh"


def test_wsl_run_drops_the_page_cache_after_the_run():
    src = RUN.read_text(encoding="utf-8")
    assert "exec bash" not in src  # exec would leave no step after the script
    assert "drop_caches" in src and "sync" in src and "MM_KEEP_CACHE" in src


@pytest.mark.skipif(os.name == "nt", reason="needs bash")
def test_wsl_run_keeps_the_scripts_exit_code():
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
        f.write("exit 7\n")
    try:
        r = subprocess.run(["bash", str(RUN), f.name], env={**os.environ, "MM_KEEP_CACHE": "1"})
        assert r.returncode == 7
    finally:
        os.unlink(f.name)
