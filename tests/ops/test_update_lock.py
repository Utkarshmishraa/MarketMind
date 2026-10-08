"""8 Oct 2026: two overlapping `marketmind update` runs restarted the services under each other's verify. The update
takes an exclusive non-blocking lock before it changes anything (the maintenance flag, the MIA update)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "marketmind.sh"


def _update_block() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("  update)   need_root update")
    return text[start:text.index(";;", text.index('/usr/local/bin/mia update', start))]


def test_update_takes_the_lock_after_the_reexec_and_before_any_change():
    block = _update_block()
    lock = block.index("flock -n 9")
    assert block.index("exec 9>/run/marketmind-update.lock") < lock
    assert block.index('exec bash "$tmp" update') < lock           # the private copy takes it, not the first process
    assert lock < block.index('> "$MAINT"') < block.index("/usr/local/bin/mia update")
    assert "exit 75" in block[lock:block.index('> "$MAINT"')]


@pytest.mark.skipif(shutil.which("flock") is None or os.name == "nt", reason="needs util-linux flock")
def test_flock_refuses_a_second_holder(tmp_path):
    lock = tmp_path / "l"
    holder = subprocess.Popen(["flock", "-n", str(lock), "sleep", "5"])
    try:
        import time
        time.sleep(0.3)
        second = subprocess.run(["flock", "-n", str(lock), "true"])
        assert second.returncode != 0
    finally:
        holder.kill()
