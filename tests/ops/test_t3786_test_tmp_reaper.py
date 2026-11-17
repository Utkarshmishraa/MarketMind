"""T-3786 (16-17 Nov 2026): a full core run left 1.6 GB of pytest temp trees in /dev/shm (the WSL VM's RAM) for hours,
holding Windows free memory at the 20% line. Two pytest.ini retention settings broke live runs and were reverted, so
the watchdog's reaper (scripts/agent-scratch-cleanup.sh --processes) removes old test temp folders itself: a finished
run's pytest-N folder (no lock, or a lock whose pid has ended) and an old guards / gate temp root, never a folder a live
run still uses (its lock names a live pid, or a live process works in it, holds a file in it or names it in TMPDIR).

A fake temp tree and a fake process table only (PYTEST_TMP_ROOTS + REAP_PROC); the real /dev/shm is never read.
Fails on the old code: the reaper removed no temp folder at all."""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAPER = ROOT / "scripts" / "agent-scratch-cleanup.sh"
HOUR = 3600


def _old(path: Path, minutes: int) -> Path:
    when = time.time() - minutes * 60
    os.utime(path, (when, when))
    return path


def _proc(proc: Path, pid: int, *, cwd: str = "/", fd: str | None = None, environ: str = "", cmd: str = "python"):
    d = proc / str(pid)
    (d / "fd").mkdir(parents=True)
    (d / "stat").write_text(f"{pid} (python) S 1 " + " ".join(["0"] * 17) + " 100 0 0\n")
    (d / "cmdline").write_bytes(cmd.replace(" ", "\0").encode())
    (d / "environ").write_bytes(environ.encode())
    os.symlink(cwd, d / "cwd")
    if fd:
        os.symlink(fd, d / "fd" / "3")


def _tree(tmp_path: Path):
    shm, proc, lock, gates = (tmp_path / n for n in ("shm", "proc", "lock", "gate-runs"))
    for d in (proc, lock, gates):
        d.mkdir()
    (proc / "uptime").write_text("100000.5 1.0\n")
    base = shm / "pytest-of-root"
    runs = {}
    for n in range(5, 11):
        runs[n] = base / f"pytest-{n}"
        (runs[n] / "test_x0").mkdir(parents=True)
    (runs[6] / ".lock").write_text("4242")          # a live run holds its lock
    (runs[7] / ".lock").write_text("999")           # its run was killed: the pid has ended
    _proc(proc, 4242)
    _proc(proc, 50, cwd=str(runs[8] / "test_x0"))   # a live process works in it
    _proc(proc, 51, fd=str(runs[10] / "test_x0" / "db.sqlite3"))   # a live process holds a file in it open
    guards = shm / "mm-guards-tmp.abc"
    gate_tmp = shm / "impact-gate-tmp.xyz"
    for d in (guards, gate_tmp):
        d.mkdir(parents=True)
    _proc(proc, 52, environ=f"PATH=/bin\0TMPDIR={gate_tmp}\0")     # a gate's pytest with its TMPDIR there
    for n, folder in runs.items():
        _old(folder, 5 if n == 9 else 300)                          # pytest-9 is young
    _old(guards, 300), _old(gate_tmp, 300)
    env = {**os.environ, "REAP_PROC": str(proc), "PYTEST_TMP_ROOTS": str(shm), "MM_HEAVY_LOCK_DIR": str(lock),
           "GATE_RUNS": str(gates), "MM_DEV_MEMORY_GUARD": "1", "REAP_LOG": str(tmp_path / "reap.log")}
    return shm, runs, guards, gate_tmp, gates, env


def _reap(env, *args):
    out = subprocess.run(["bash", str(REAPER), "--processes", *args], env=env, capture_output=True, text=True,
                         timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    return out.stdout


def test_finished_runs_folders_go_and_live_runs_folders_stay(tmp_path):
    shm, runs, guards, gate_tmp, _, env = _tree(tmp_path)
    out = _reap(env)
    assert not runs[5].exists() and not runs[7].exists() and not guards.exists(), out
    assert runs[6].exists() and runs[8].exists() and runs[9].exists() and runs[10].exists() and gate_tmp.exists()
    assert "test temp reaper: removed 3 old test temp folder(s)" in out
    assert "its run finished (no lock)" in out and "its lock names pid 999, which has ended" in out
    log = (tmp_path / "reap.log").read_text(encoding="utf-8")
    assert log.count("stopped ") == 3 and str(runs[6]) not in log


def test_a_dry_run_removes_nothing_and_a_running_gate_keeps_its_temp_roots(tmp_path):
    shm, runs, guards, gate_tmp, gates, env = _tree(tmp_path)
    out = _reap(env, "--dry-run")
    assert out.count("would stop") == 3 and runs[5].exists() and guards.exists()
    (gates / "run.1").mkdir()
    (gates / "run.1" / "gate.pid").write_text("4242\n")               # a live release gate
    out = _reap(env)
    assert guards.exists() and not runs[5].exists(), out             # pytest folders still follow their own rule


def test_a_fixture_process_table_never_judges_the_real_memory_disk(tmp_path):
    _, _, _, _, _, env = _tree(tmp_path)
    env.pop("PYTEST_TMP_ROOTS")
    out = _reap(env)
    assert "test temp reaper" not in out
