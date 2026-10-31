"""T-1709: wall-clock-sensitive tests are found automatically, not from a hand-kept list.

Gate c5fc7ebb (24 Oct 2026) failed two wall-clock tests under parallel load that were not on the release gate's TIMING
list. The list is gone: a test file that asserts an elapsed wall-clock time stays below a bound carries
`pytestmark = pytest.mark.timing`, the gate (scripts/release-gate.sh), the dev gate and the hotfix plan read the marked
files with tests/ops/architecture/source_scan.py, and this meta-check fails when such an assert has no marker."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from architecture.source_scan import has_timing_marker, list_test_files, timing_files, wall_clock_upper_bounds

ROOT = Path(__file__).resolve().parents[2]
GATE = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
BASH = shutil.which("bash")
linux = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")


def test_every_wall_clock_upper_bound_is_in_a_timing_marked_file():
    unmarked = []
    for rel in list_test_files(ROOT):
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        lines = wall_clock_upper_bounds(text)
        if lines and not has_timing_marker(text):
            unmarked.append(f"{rel}: lines {lines}")
    assert unmarked == [], ("these files assert an elapsed wall-clock time below a bound (they fail under the gate's "
                            "parallel load): add `pytestmark = pytest.mark.timing` (or move the test to an injected "
                            "clock):\n" + "\n".join(unmarked))


def test_the_gates_read_the_marker_and_no_hand_kept_list_is_left():
    assert "TIMING=(" not in GATE
    assert 'mapfile -t TIMING < <("$MIA_PY" "$WORK/tests/ops/architecture/source_scan.py" timing "$WORK")' in GATE
    assert '{ echo "cannot list the timing-marked test files"; exit 2; }' in GATE   # an unreadable list stops the gate
    dev = (ROOT / "scripts" / "dev-gate.sh").read_text(encoding="utf-8")
    assert "TIMING=(" not in dev   # T-2123: the tested dev gate is the change-impact gate (hotfix_plan reads the marker)
    hotfix = (ROOT / "scripts" / "hotfix_plan.py").read_text(encoding="utf-8")
    assert "has_timing_marker" in hotfix and "TIMING=" not in hotfix


def test_the_marker_is_registered_for_mia_and_ops():
    for conftest in ("core/conftest.py", "tests/ops/conftest.py", "core/broker/tests/conftest.py"):
        assert '"markers", "timing:' in (ROOT / conftest).read_text(encoding="utf-8"), conftest
    # T-1733: aiad runs with its own pyproject as the ini file
    import tomllib
    aiad = tomllib.loads((ROOT / "ai" / "pyproject.toml").read_text(encoding="utf-8"))
    assert any(m.startswith("timing:") for m in aiad["tool"]["pytest"]["ini_options"].get("markers", [])), "aiad markers"


def test_the_files_c5fc7ebb_missed_are_marked():
    marked = timing_files(ROOT)
    for rel in ("core/ideas/tests/test_t1515_endpoint_budget.py",
                "core/market_data/tests/test_t1086_off_market_last_session.py"):
        assert rel in marked, rel


@linux
def test_marked_files_leave_the_parallel_run_and_run_one_process_each(tmp_path):
    # the gate's own timing_files()/is_guard() on a fake export: the marked file is split out, the guard is not
    work = tmp_path / "src"
    (work / "core" / "x" / "tests").mkdir(parents=True)
    (work / "core" / "x" / "tests" / "test_fast.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    start, end = GATE.index("is_guard() {"), GATE.index("guard_ignores() {")
    script = "\n".join([f'WORK="{work}"', "TIMING=(core/x/tests/test_slow.py core/x/tests/test_guard.py core/y/tests/test_z.py)",
                        "GUARD_ENTRIES=(tests/ops/architecture core/x/tests/test_guard.py)",
                        f'touch "{work}/core/x/tests/test_slow.py" "{work}/core/x/tests/test_guard.py"',
                        GATE[start:end], f'timing_files "{work}/core" x/tests'])
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["x/tests/test_slow.py"]
