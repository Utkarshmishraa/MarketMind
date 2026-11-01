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
STUB_SUITE = """#!/bin/bash
# a suite whose runner starts a worker in its own process group (as a test runner does)
setsid sleep 300 &
echo $! > "$STUB_PIDS/worker"
sleep 300 &
echo $! > "$STUB_PIDS/runner"
wait
"""


def _wait_for_pids(folder: Path, names: tuple[str, ...], seconds: float) -> list[int] | None:
    """T-2579 (31 Oct: test_t1628, which runs this file inside, failed once in a parallel guard run): the stub's
    `echo $! > file` creates the file before it writes the pid, so waiting for the file alone and reading it at once
    raced (int('') under load). A pid counts only once its whole line is written; None when the time runs out."""
    deadline = time.monotonic() + seconds
    while True:
        texts = [(folder / n).read_text() if (folder / n).is_file() else "" for n in names]
        if all(t.endswith("\n") and t.strip().isdigit() for t in texts):
            return [int(t) for t in texts]
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.05)


def test_a_pid_file_counts_only_once_its_pid_is_written(tmp_path):
    (tmp_path / "worker").write_text("")                         # created by the redirection, not written yet
    (tmp_path / "runner").write_text("12\n")
    assert _wait_for_pids(tmp_path, ("worker", "runner"), 0.2) is None
    (tmp_path / "worker").write_text("34\n")
    assert _wait_for_pids(tmp_path, ("worker", "runner"), 0.2) == [34, 12]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = Path(f"/proc/{pid}/stat")
    return not (stat.is_file() and stat.read_text().split()[2] == "Z")


@pytest.mark.skipif(not sys.platform.startswith("linux") or shutil.which("bash") is None, reason="runs the bash gate")
def test_stopping_run_gate_stops_its_whole_process_tree(tmp_path, git_sandbox):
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
    pids = tmp_path / "pids"
    pids.mkdir()
    env.update(STUB_PIDS=str(pids), GATE_RUNS=str(tmp_path / "runs"), GATE_SHM=str(tmp_path), GATE_NO_SCOPE="1",
               MM_GATE_NICED="1", MM_KEEP_CACHE="1")
    gate = subprocess.Popen(["bash", str(repo / "scripts" / "run-gate.sh")], cwd=repo, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started = _wait_for_pids(pids, ("worker", "runner"), 120)
    if started is None:
        gate.kill()
        pytest.fail("run-gate.sh never started the stub suite's processes within 120 s")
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
