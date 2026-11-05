"""R11-35 (T-2640): the test-process service-token folder is removed when the process ends (it was left in /dev/shm by
every test run)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[3]


def test_the_token_folder_is_gone_after_the_process_exits(tmp_path):
    env = {**os.environ, "TMPDIR": str(tmp_path), "PYTHONPATH": str(CORE)}
    code = ("import shared.observability.tests.service_token_setup as s; "
            "print(s.TEST_SERVICE_TOKEN_FILE.parent); assert s.TEST_SERVICE_TOKEN_FILE.exists()")
    out = subprocess.run([sys.executable, "-c", code], cwd=CORE, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    folder = Path(out.stdout.strip().splitlines()[-1])
    assert folder.parent == tmp_path and folder.name.startswith("mm-service-token-")
    assert not folder.exists()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("mm-service-token-")]
