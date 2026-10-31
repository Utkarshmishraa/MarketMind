"""A configured Python suite must actually contain Python tests."""
from pathlib import Path
import re


def test_release_gate_python_directory_jobs_are_collectable():
    root = Path(__file__).resolve().parents[2]
    gate = (root / "scripts/release-gate.sh").read_text(encoding="utf-8")
    loop = re.search(r"for d in ([^\n;]+); do\n[^\n]*pysuite", gate)
    assert loop, "expected the per-service Python suite registration"
    for target in loop.group(1).split():
        directory = root / "core" / target
        assert any(directory.rglob("test_*.py")), f"Python gate suite has no Python tests: {target}"
