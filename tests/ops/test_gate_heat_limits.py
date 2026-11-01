"""Owner 29 Oct 2026 ("fix our heavy gates ... its time for system performance"; the machine ran at 98 % memory and
85 C while a gate shared it with a live backtest rebuild): the gates never run more processes than half the CPUs, every
gate process runs at nice 10 or lower priority, and the gate's memory scope is sized from the WSL memory limit
(deploy/ops.conf GATE_MEMORY_HIGH / _MAX on the 12 GB WSL; at most 3.5 / 4.5 GB below 10 GB)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

from gate_harness import BASH, LINUX, ROOT

linux = pytest.mark.skipif(not LINUX, reason="needs bash on Linux (the gate runs in WSL)")
HEAVY = ROOT / "scripts" / "heavy-run.sh"
GATES = ("scripts/run-gate.sh", "scripts/impact-gate.sh", "scripts/dev-gate.sh", "scripts/guards.sh",
         "scripts/hotfix-check.sh")


def _heavy(tmp_path, call: str, **env) -> str:
    full = {**os.environ, "MM_HEAVY_LOCK_DIR": str(tmp_path / "locks"), **{k: str(v) for k, v in env.items()}}
    out = subprocess.run([BASH, "-c", f'source "{HEAVY}"; {call}'], capture_output=True, text=True, env=full, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


@linux
@pytest.mark.parametrize("cpus, asked, want", [(22, 10, 10), (22, 16, 11), (8, 6, 4), (6, 4, 3), (1, 4, 1), (2, 0, 1),
                                               (12, "x", 6)])
def test_the_process_count_is_never_more_than_half_the_cpus(tmp_path, cpus, asked, want):
    assert _heavy(tmp_path, f"heavy_cpu_cap {asked}", MM_NPROC=cpus) == str(want)


@linux
@pytest.mark.parametrize("cpus, want", [(12, 3), (16, 4), (22, 5), (8, 2), (2, 2)])
def test_in_the_freeze_a_gate_uses_a_quarter_of_the_real_cpus(tmp_path, cpus, want):
    """T-2384 (WSL 12 CPUs, was 16): old rule "4 on 16+ CPUs, else 2" read a fixed 16, so 12 CPUs fell to 2."""
    assert _heavy(tmp_path, "heavy_freeze_jobs", MM_NPROC=cpus) == str(want)


def test_no_gate_sizes_itself_from_a_fixed_cpu_count():
    for rel in ("scripts/impact-gate.sh", "scripts/hotfix-check.sh"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "-ge 16" not in text and "heavy_freeze_jobs" in text, rel


@linux
@pytest.mark.parametrize("wsl_mb, conf, want", [
    (12288, None, "5120 6144"),                       # the 12 GB WSL: deploy/ops.conf 5 / 6 GB
    (16384, None, "5120 6144"),
    (8192, None, "3584 4608"),                        # below 10 GB: 3.5 / 4.5 GB
    (8192, ("3G", "4G"), "3072 4096"),                # a smaller setting stays
    (12288, ("7G", "6G"), "6144 6144"),               # MemoryHigh never above MemoryMax
])
def test_the_memory_scope_is_sized_from_the_wsl_limit(tmp_path, wsl_mb, conf, want):
    (tmp_path / "meminfo").write_text(f"MemTotal: {wsl_mb * 1024} kB\nMemAvailable: 1 kB\n", encoding="utf-8")
    env = {"MM_MEMINFO": tmp_path / "meminfo"}
    if conf:
        (tmp_path / "ops.conf").write_text(f"GATE_MEMORY_HIGH={conf[0]}\nGATE_MEMORY_MAX={conf[1]}\n", encoding="utf-8")
        env["MM_OPS_CONF"] = tmp_path / "ops.conf"
    assert _heavy(tmp_path, "heavy_gate_memory", **env) == want


def test_every_gate_script_lowers_its_priority_and_the_gates_cap_their_processes():
    for rel in GATES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        head = text[:text.index('REPO="') if 'REPO="' in text else len(text)]
        assert 'exec nice -n $(( 10 - $(nice) )) bash "$0" "$@"' in head, rel   # before any work
    impact = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
    assert 'heavy_cpu_cap "$JOBS"' in impact
    assert impact.index('heavy_cpu_cap "$JOBS"') > impact.index("IMPACT_JOBS")   # after every way of setting JOBS
    full = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
    assert 'heavy_cpu_cap "$GATE_JOBS"' in full


@linux
def test_a_gate_process_runs_at_nice_10_and_a_lower_priority_is_kept(tmp_path):
    t = tmp_path / "tree"
    for rel in ("scripts/guards.sh", "scripts/heavy-run.sh", "scripts/gate_shards.py", "tests/ops/architecture/source_scan.py"):
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, t / rel)
    (t / "tests" / "guards.txt").write_text("tests/test_n.py\n", encoding="utf-8")
    (t / "tests" / "test_n.py").write_text(
        f"import os\ndef test_n():\n    open({str(tmp_path / 'nice')!r}, 'a').write(f'{{os.nice(0)}}\\n')\n",
        encoding="utf-8")
    env = {**os.environ, "MIA_PY": sys.executable, "GATE_CACHE": str(tmp_path / "cache"), "GUARDS_JOBS": "1",
           "TMPDIR": str(tmp_path)}
    env.pop("MM_GATE_NICED", None)
    run = subprocess.run([BASH, str(t / "scripts" / "guards.sh"), str(t), "x"], capture_output=True, text=True,
                         env=env, timeout=300)
    assert run.returncode == 0, run.stdout + run.stderr
    run = subprocess.run(["nice", "-n", "15", BASH, str(t / "scripts" / "guards.sh"), str(t), "y"], capture_output=True,
                         text=True, env=env, timeout=300)
    assert run.returncode == 0, run.stdout + run.stderr
    seen = [int(x) for x in (tmp_path / "nice").read_text().split()]
    start = os.nice(0)
    assert seen[0] == max(10, start)                 # raised to 10 (the test runner itself may already be niced)
    assert seen[1] == min(19, max(15 + start, 10))   # an already lower priority is never raised back to 10
