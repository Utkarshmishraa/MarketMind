"""T-1406: the release gate's scheduler fills free slots instead of stopping at the first job that does not fit.

22 Oct (owner capped WSL at 6 CPUs): gate 34b86c1c took 10m20s with GATE_JOBS=4. Its client e2e needed 3 free slots, so
the old loop `break`-ed there and the orchestrator shards behind it waited (shard 1 started at 155 s, shards 2-4 at
341 s) while slots sat idle. These tests run the gate's real scheduler block (from the `scheduler` marker to `T_PAR=`)
on a fake job table. The jobs wait on a FIFO, not on time: a job that only a later job can release fails (timeout) on
the old loop and passes on the backfilling one, so the test needs no sleeps or clock assumptions."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")

START = "# ---------------------------------------------------------------- scheduler\n"
END = "T_PAR=$(date +%s)\n"


def scheduler_block() -> str:
    assert START in GATE and END in GATE
    return GATE[GATE.index(START):GATE.index(END)]


def run_scheduler(tmp_path: Path, jobs: list[tuple[str, int, str]], estimates: dict[str, int], slots: int = 4,
                  deps: dict[str, str] | None = None):
    """jobs: (id, weight, command) in queue order; deps: id -> space-separated job ids. Returns (stdout, start order)."""
    fifo = tmp_path / "release"
    os.mkfifo(fifo)
    starts = tmp_path / "starts.log"
    lines = ["set -uo pipefail", f"GATE_JOBS={slots}", f'RES="{tmp_path}/res"; TMPS="{tmp_path}/tmp"',
             'mkdir -p "$RES" "$TMPS"', f'export F="{fifo}" S="{starts}"',
             "declare -A JW=() JD=() JC=() JL=() JS=() JT0=() JT1=() PIDJ=() JNICE=() JE=()", "ORDER=()"]
    for jid, weight, cmd in jobs:
        body = _q(f'echo {jid} >>"$S"; {cmd}')
        lines += [f"ORDER+=({jid}); JW[{jid}]={weight}; JD[{jid}]='{(deps or {}).get(jid, '')}'; JS[{jid}]=pending; "
                  f"JL[{jid}]={jid}",
                  f"JC[{jid}]={body}"]
    lines += [f"JE[{k}]={v}" for k, v in estimates.items()]
    script = "\n".join(lines) + "\n" + scheduler_block()
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout, starts.read_text().split()


def _q(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


WAIT = 'timeout 15 bash -c \'read -r _ <"$F"\' && echo "x released" || echo "x TIMED OUT"'
RELEASE = 'timeout 15 bash -c \'echo go >"$F"\' || true'


def test_a_job_that_fits_starts_beside_a_waiting_heavy_job(tmp_path):
    # x (2 slots) runs; y needs 3 and must wait; z (1 slot) fits in the slot y will not need, so it starts at once.
    # The old loop stopped at y: z waited for x, and x (released only by z) timed out.
    out, order = run_scheduler(tmp_path, [("x", 2, WAIT), ("y", 3, "true"), ("z", 1, RELEASE)], {})
    assert "x released" in out and "TIMED OUT" not in out
    assert order.index("z") < order.index("y")


def test_a_measured_short_job_backfills_before_the_reservation(tmp_path):
    # z needs the 2 slots y is waiting for, but its estimate (1 s) ends long before x's (100 s): it may run first
    out, order = run_scheduler(tmp_path, [("x", 2, WAIT), ("y", 3, "true"), ("z", 2, RELEASE)], {"x": 100, "z": 1})
    assert "x released" in out and "TIMED OUT" not in out
    assert order.index("z") < order.index("y")


def test_the_waiting_job_keeps_its_slots_from_an_unmeasured_job(tmp_path):
    # z has no estimate and needs the slots y is waiting for: it may not overtake y (no starvation of the heavy job)
    out, order = run_scheduler(tmp_path, [("x", 2, "true"), ("y", 3, "true"), ("z", 2, "true")], {"x": 100})
    assert order == ["x", "y", "z"]


def test_a_job_waiting_only_for_a_running_dependency_keeps_its_slot(tmp_path):
    # gate 8a95aa0f: the orchestrator shards wait ~8 s for their collection (p); the desk browser jobs (d) took every
    # slot in those 8 s and the shards started at 71-94 s. Now s reserves its slot while p runs, so the unmeasured d
    # (3 slots, it would leave none for s) waits for s instead of overtaking it.
    out, order = run_scheduler(tmp_path, [("p", 1, "true"), ("s", 1, "true"), ("d", 3, "true")], {}, deps={"s": "p"})
    assert order == ["p", "s", "d"]


def test_every_job_runs_exactly_once(tmp_path):
    jobs = [(f"j{k}", w, "true") for k, w in enumerate([3, 1, 2, 1, 4, 1, 0, 2])]
    out, order = run_scheduler(tmp_path, jobs, {"j0": 5, "j3": 1})
    assert sorted(order) == sorted(j for j, _, _ in jobs)


ORDER_START = "declare -A JE=() _bl=()\n"
ORDER_END = "# ---------------------------------------------------------------- scheduler\n"


def start_order(tmp_path: Path, jobs: list[tuple[str, int, str]], cache: str, sharded: dict[str, int]) -> list[str]:
    """Runs the gate's start-order block on jobs (id, weight, deps) with a job-secs cache; returns ORDER."""
    assert ORDER_START in GATE and ORDER_END in GATE
    block = GATE[GATE.index(ORDER_START):GATE.index(ORDER_END)]
    (tmp_path / "job-secs.txt").write_text(cache)
    lines = ["set -uo pipefail", f'GATE_CACHE="{tmp_path}"',
             "declare -A JW=() JD=() JS=() SHARDED=()", "ORDER=()"]
    for jid, weight, deps in jobs:
        lines.append(f"ORDER+=({jid}); JW[{jid}]={weight}; JD[{jid}]='{deps}'; JS[{jid}]=pending")
    lines += [f"SHARDED[{k}]={v}" for k, v in sharded.items()]
    script = "\n".join(lines) + "\n" + block + 'printf "%s\n" "${ORDER[@]}"\n'
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout.split()


def test_the_longest_chain_starts_first_and_new_shards_share_the_suites_measured_total(tmp_path):
    # 22 Oct: the last gate ran 2 shards (100 s each); this one runs 3, so orch-s3 has no line of its own. It must get
    # the suite's share (200 / 3 = 66 s), not the 30 s default that put shards 5 and 6 behind 60-second jobs.
    jobs = [("x", 1, ""), ("orch-plan", 1, ""), ("orch-s1", 1, "orch-plan"), ("orch-s2", 1, "orch-plan"),
            ("orch-s3", 1, "orch-plan"), ("orch", 0, "orch-s1 orch-s2 orch-s3"), ("build", 2, ""), ("e2e", 2, "build")]
    cache = "100 orch-s1\n100 orch-s2\n8 orch-plan\n60 x\n20 build\n200 e2e\n"
    order = start_order(tmp_path, jobs, cache, {"orch": 3})
    assert sorted(order) == sorted(j for j, _, _ in jobs)               # a permutation: no job added or dropped
    assert order[:2] == ["build", "e2e"]                                # 220 s chain first
    assert order.index("orch-s3") < order.index("x")                    # 66 s share, not the 30 s default
    assert order.index("orch-plan") < order.index("orch-s1")
