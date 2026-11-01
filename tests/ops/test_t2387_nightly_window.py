"""T-2387 (owner 30 Oct 2026, 07:35): `scripts\\mm.ps1 rest` run at 07:20 on a trading day started the nightly full
suite, which ran into the 08:00 morning start; stopping run-gate.sh left its Playwright runner alive.

Fails on the old code: do_rest started the suite at any hour, and run-gate.sh waited on the suite in the foreground
without a handler, so a TERM ended only the shell and every process it had started kept running.
Fixed clocks, a fake host (no Docker, no process of the machine), a stub suite in a temp repository."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.usefixtures("git_sandbox")   # T-1628: git runs only in a sandboxed environment


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t2387", ROOT / "deploy" / "docker" / "rest_cycle.py")


@pytest.fixture(autouse=True)
def _no_real_deploy_lock(monkeypatch):
    """T-2442: the rest takes the machine's deploy lock; a test never touches the real local-data one."""
    monkeypatch.setattr(rc, "acquire_deploy_lock", lambda *a, **k: rc._NoLock())
CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
FRI, SUN, MON = date(2026, 10, 16), date(2026, 10, 18), date(2026, 10, 19)


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def test_ops_conf_names_the_suite_run_time():
    assert int(CONF["NIGHTLY_RUN_MINUTES"]) == 120 and CONF["MORNING_START"] == "CM_CAS.open-75m"


@pytest.mark.parametrize("now,action,words", [
    (at(FRI, 7, 20), "skip", "too close to the morning start (2026-10-16 08:00 IST is 40 min away"),
    (at(FRI, 10, 0), "skip", "inside the trading day 08:00-15:45 IST"),
    (at(FRI, 21, 0), "start", "next morning start (2026-10-19 08:00 IST)"),
    (at(SUN, 22, 0), "start", "next morning start (2026-10-19 08:00 IST) is 600 min away"),
    (at(MON, 6, 30), "skip", "too close to the morning start (2026-10-19 08:00 IST is 90 min away"),
    (at(MON, 5, 59), "start", "is 121 min away"),
])
def test_the_nightly_suite_starts_only_when_it_can_finish_before_the_morning_start(now, action, words):
    decision = rc.nightly_decision(now, CONF, SCHEDULE)
    assert decision["action"] == action and words in decision["reason"], decision


def test_no_run_time_or_no_schedule_skips_the_suite():
    assert rc.nightly_decision(at(FRI, 21), {**CONF, "NIGHTLY_RUN_MINUTES": ""}, SCHEDULE)["action"] == "skip"
    # unreadable schedule: every weekday is held whole (fail closed), so Friday night cannot start it
    assert rc.nightly_decision(at(FRI, 21), CONF, None)["action"] == "skip"


class Host:
    def __init__(self, now: datetime):
        self.clock, self.lines, self.commands, self.started = now, [], [], []

    def run(self, argv, timeout=3600):
        self.commands.append(list(argv))
        return 0, "done"

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return self.clock

    def say(self, line):
        self.lines.append(line)


def test_a_morning_rest_stops_the_stack_but_never_starts_the_suite(tmp_path):
    host = Host(at(FRI, 7, 20))
    assert rc.do_rest(host, "2026-10-15", state_dir=tmp_path, freeze_held=False, conf=CONF, schedule=SCHEDULE) == 0
    assert host.started == [] and host.commands[0][-2:] == ["-Action", "down"]
    assert "nightly suite skipped: too close to the morning start" in host.lines[-1]
    row = json.loads((tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()[-1])
    assert row["nightly"].startswith("nightly suite skipped: too close to the morning start")
    night = Host(at(FRI, 21, 0))
    assert rc.do_rest(night, "2026-10-16", state_dir=tmp_path, freeze_held=False, conf=CONF, schedule=SCHEDULE) == 0
    assert night.started == [rc.NIGHTLY] and "nightly full suite started" in night.lines[-1]


# -- stopping run-gate.sh stops everything it started -----------------------------------------------------------------
# T-2614: a pid the stub cannot write (a full /dev/shm: the guards' TMPDIR is in RAM) ends the suite with 97 at once (its
# sleeps stopped); the old stub carried on, the file stayed empty and the test waited out its 120 s with no reason
STUB_SUITE = """#!/bin/bash
# a suite whose runner starts a worker in its own process group (as a test runner does)
setsid sleep 300 &
echo $! > "$STUB_PIDS/worker" || { kill $(jobs -p); exit 97; }
sleep 300 &
echo $! > "$STUB_PIDS/runner" || { kill $(jobs -p); exit 97; }
wait
"""
PID_WAIT_S = 120


def _wait_for_pids(folder: Path, names: tuple[str, ...], seconds: float, running=lambda: True) -> list[int] | None:
    """T-2579 (31 Oct: test_t1628, which runs this file inside, failed once in a parallel guard run): the stub's
    `echo $! > file` creates the file before it writes the pid, so waiting for the file alone and reading it at once
    raced (int('') under load). A pid counts only once its whole line is written; None when the time runs out.
    T-2614 (1 Nov: 'never started ... within 120 s' in the dev gate, passed alone): the wait also ends, with None, as
    soon as `running()` says the gate has exited: a gate that stopped before its suite wrote the pids never writes them,
    so waiting the full time for them was waiting on the wrong signal and hid the gate's own exit code and output."""
    deadline = time.monotonic() + seconds
    while True:
        texts = [(folder / n).read_text() if (folder / n).is_file() else "" for n in names]
        if all(t.endswith("\n") and t.strip().isdigit() for t in texts):
            return [int(t) for t in texts]
        if not running() or time.monotonic() >= deadline:
            return None
        time.sleep(0.05)


def test_a_pid_file_counts_only_once_its_pid_is_written(tmp_path):
    (tmp_path / "worker").write_text("")                         # created by the redirection, not written yet
    (tmp_path / "runner").write_text("12\n")
    assert _wait_for_pids(tmp_path, ("worker", "runner"), 0.2) is None
    (tmp_path / "worker").write_text("34\n")
    assert _wait_for_pids(tmp_path, ("worker", "runner"), 0.2) == [34, 12]


def test_the_pid_wait_ends_when_the_gate_has_exited(tmp_path):
    t0 = time.monotonic()
    assert _wait_for_pids(tmp_path, ("worker", "runner"), PID_WAIT_S, running=lambda: False) is None
    assert time.monotonic() - t0 < 5, "the wait went on after the gate had exited"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = Path(f"/proc/{pid}/stat")
    return not (stat.is_file() and stat.read_text().split()[2] == "Z")


def _start_gate(tmp_path: Path, git_sandbox: dict, pids: Path):
    """run-gate.sh on a temp repository whose suite is STUB_SUITE; its output goes to tmp_path/gate.out."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "run-gate.sh", repo / "scripts" / "run-gate.sh")
    (repo / "scripts" / "release-gate.sh").write_text(STUB_SUITE, encoding="utf-8")
    (repo / "scripts" / "market_hours_guard.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (repo / "scripts" / "heavy-run.sh").write_text("heavy_run_acquire() { :; }\nheavy_gate_memory() { echo '1 1'; }\n",
                                                   encoding="utf-8")
    env = dict(git_sandbox)
    for args in (["init", "-q"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True, env=env)
    env.update(STUB_PIDS=str(pids), GATE_RUNS=str(tmp_path / "runs"), GATE_SHM=str(tmp_path), GATE_NO_SCOPE="1",
               MM_GATE_NICED="1", MM_KEEP_CACHE="1")
    with (tmp_path / "gate.out").open("wb") as sink:
        return subprocess.Popen(["bash", str(repo / "scripts" / "run-gate.sh")], cwd=repo, env=env,
                                stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT)


def _wait_for_suite(gate, tmp_path: Path, pids: Path) -> tuple[list[int] | None, str]:
    """The stub's pids, or None and why: the gate's exit code, its output and log, the pid files, the free space."""
    t0 = time.monotonic()
    started = _wait_for_pids(pids, ("worker", "runner"), PID_WAIT_S, running=lambda: gate.poll() is None)
    if started is not None:
        return started, ""
    if gate.poll() is None:
        gate.kill()
        gate.wait()
    space = shutil.disk_usage(tmp_path)
    logs = {p.name: p.read_text(errors="replace")[-1500:] for p in tmp_path.glob("gate-*.log")}
    files = {p.name: p.read_text(errors="replace") for p in pids.glob("*")} if pids.is_dir() else "no pid folder"
    output = (tmp_path / "gate.out").read_text(errors="replace")[-1500:]
    return None, (f"run-gate.sh never started the stub suite's processes: gate exit {gate.returncode} after "
                  f"{time.monotonic() - t0:.1f} s (limit {PID_WAIT_S} s); pid files {files!r}; "
                  f"{space.free // 2**20} MB free in {tmp_path}; output {output!r}; logs {logs!r}")


@pytest.mark.skipif(not sys.platform.startswith("linux") or shutil.which("bash") is None, reason="runs the bash gate")
def test_a_suite_that_cannot_record_its_pids_fails_at_once_with_the_reason(tmp_path, git_sandbox):
    """T-2614: what a full /dev/shm does to the stub (its pid write fails). Before: an empty pid file and a blind
    120 s wait ending 'never started'. Now: the suite exits 97, the gate passes that on and the wait stops at once."""
    gate = _start_gate(tmp_path, git_sandbox, tmp_path / "not-there")   # every pid write fails
    t0 = time.monotonic()
    started, why = _wait_for_suite(gate, tmp_path, tmp_path / "not-there")
    assert started is None
    assert time.monotonic() - t0 < 30, f"the test waited on the pids after the gate had exited: {why}"
    assert "gate exit 97" in why and "No such file or directory" in why, why


@pytest.mark.skipif(not sys.platform.startswith("linux") or shutil.which("bash") is None, reason="runs the bash gate")
def test_stopping_run_gate_stops_its_whole_process_tree(tmp_path, git_sandbox):
    pids = tmp_path / "pids"
    pids.mkdir()
    gate = _start_gate(tmp_path, git_sandbox, pids)
    started, why = _wait_for_suite(gate, tmp_path, pids)
    if started is None:
        pytest.fail(why)
    try:
        assert all(_alive(p) for p in started)
        gate.send_signal(signal.SIGTERM)   # what `pkill run-gate.sh` sends
        assert gate.wait(timeout=30) == 143
        deadline = time.monotonic() + 10
        while any(_alive(p) for p in started) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not any(_alive(p) for p in started), "a process the gate started outlived it"
    finally:
        for p in started:
            if _alive(p):
                os.kill(p, signal.SIGKILL)
