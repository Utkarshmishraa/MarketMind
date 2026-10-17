"""T-867: the release gate ran mia/signal_engine/tests in a venv without pyarrow/duckdb, so test_scanner_service.py
and six other files skipped at import and the gate still printed [PASS]. These tests pin the guard: the gate sets
SIGNAL_ENGINE_REQUIRE_STACK=1, and under it the suite fails (not skips) when any package of the engine's optional stack
is missing. The stack list is the one the engine and the Docker image use (signal-engine.optional.txt)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIA = ROOT / "mia"
GATE = (ROOT / "scripts/release-gate.sh").read_text(encoding="utf-8")
CONFTEST = MIA / "signal_engine/tests/conftest.py"
SMALL = "signal_engine/tests/test_store.py"


def _collect(env_extra: dict[str, str], shadow: Path | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "SIGNAL_ENGINE_REQUIRE_STACK"}
    env.update(env_extra)
    if shadow is not None:
        env["PYTHONPATH"] = str(shadow) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run([sys.executable, "-m", "pytest", SMALL, "--collect-only", "-q", "-p", "no:cacheprovider"],
                          cwd=MIA, env=env, capture_output=True, text=True, timeout=300)


def test_gate_exports_the_require_stack_switch_before_any_suite():
    m = re.search(r"^export SIGNAL_ENGINE_REQUIRE_STACK=1$", GATE, re.M)
    assert m, "release-gate.sh must export SIGNAL_ENGINE_REQUIRE_STACK=1"
    assert m.start() < GATE.index("pysuite orch "), "the switch must be set before the job table"


def test_required_stack_matches_engine_and_image_pins():
    sys.path.insert(0, str(MIA))
    try:
        from signal_engine import capabilities
    finally:
        sys.path.remove(str(MIA))
    text = CONFTEST.read_text(encoding="utf-8")
    m = re.search(r"REQUIRED_STACK = \(([^)]*)\)", text)
    assert m
    required = tuple(re.findall(r'"([^"]+)"', m.group(1)))
    assert required == capabilities.PACKAGES
    pins = (MIA / "requirements/signal-engine.optional.txt").read_text(encoding="utf-8")
    for name in required:
        assert re.search(rf"^{name}==\S+$", pins, re.M), f"{name} is not pinned in signal-engine.optional.txt"


def test_missing_package_fails_the_suite_under_the_switch(tmp_path):
    (tmp_path / "duckdb.py").write_text("raise ImportError(\"No module named 'duckdb'\")\n", encoding="utf-8")
    res = _collect({"SIGNAL_ENGINE_REQUIRE_STACK": "1"}, shadow=tmp_path)
    out = res.stdout + res.stderr
    assert res.returncode not in (0, 5), out
    assert "SIGNAL_ENGINE_REQUIRE_STACK=1" in out and "duckdb" in out and "install-signal-engine-optional.sh" in out


def test_without_the_switch_a_missing_package_still_only_skips(tmp_path):
    (tmp_path / "duckdb.py").write_text("raise ImportError(\"No module named 'duckdb'\")\n", encoding="utf-8")
    res = _collect({}, shadow=tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
