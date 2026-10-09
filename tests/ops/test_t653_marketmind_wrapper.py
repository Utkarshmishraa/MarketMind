"""T-653 (10 Oct 2026): `marketmind update` looped forever with an empty log.

Root cause: /usr/local/bin/marketmind was a symlink to /opt/marketmind/scripts/marketmind.sh. install-suite.sh wrote the
wrapper with `cat >`, which follows the symlink, so the real script was replaced by a wrapper that execs itself.
This test runs the installer's own wrapper block against a symlink in a temp dir: the link target must survive and the
wrapper must become a regular file. It fails on the old installer (no `rm -f` before the write)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "scripts" / "install-suite.sh"
START = ROOT / "scripts" / "Start-MarketMind.ps1"
BIN = "/usr/local/bin/marketmind"


def wrapper_block() -> str:
    lines = INSTALL.read_text(encoding="utf-8").splitlines()
    cat = next(i for i, l in enumerate(lines) if l.startswith("cat > " + BIN))
    end = next(i for i, l in enumerate(lines) if l.startswith("chmod 0755 " + BIN))
    start = cat - 1 if lines[cat - 1].startswith("rm -f " + BIN) else cat   # include the guard when present
    return "\n".join(lines[start:end + 1])


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_wrapper_write_never_follows_a_symlink(tmp_path):
    target = tmp_path / "marketmind.sh"
    target.write_text("#!/usr/bin/env bash\necho real operator script\n", encoding="utf-8")
    link = tmp_path / "marketmind"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks not permitted here")
    block = wrapper_block().replace(BIN, link.as_posix()).replace("chown root:root", ": ")
    subprocess.run(["bash", "-c", block], check=True)
    assert target.read_text(encoding="utf-8").endswith("echo real operator script\n")   # the checkout script survives
    assert not link.is_symlink()
    assert "exec env MARKETMIND_SUITE_DIR=/opt/marketmind" in link.read_text(encoding="utf-8")


def test_launch_hook_does_not_resolve_the_wrapper():
    text = START.read_text(encoding="utf-8-sig")
    assert "readlink -f /usr/local/bin/marketmind" not in text
    assert re.search(r"python3 /usr/local/lib/marketmind/scripts/launch_tasks\.py launch", text)
    assert "launch_tasks.py" in INSTALL.read_text(encoding="utf-8")   # shipped in the root-owned snapshot
