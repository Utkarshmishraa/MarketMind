"""T-1561: the release gate fails CLOSED.

23 Oct 23:50: gate d37fdbf2 printed "RELEASE GATE PASSED" after 2m40s while its log showed [FAIL] mia-client vitest,
[FAIL] e2e desk-case-order-ui and desk-v2-a-ui, and "res/<suite>.failed: No such file or directory" for the orchestrator
shards 7-8, mia3, restart, server and more: its work dir under /tmp was deleted at ~93 s, every later result file was
missing, and the verdict skipped a missing failed-list instead of failing it.

These tests run the gate's real scheduler, timing-phase and verdict code (from the `scheduler` marker to the end of
scripts/release-gate.sh) on a fake job table, and scripts/run-gate.sh --cleanup on temp dirs. Each fails on the old
scripts (the missing result, the [FAIL] line and the silent job all passed; ui_aggregate passed with no status file;
cleanup was `rm -rf /tmp/release-gate.*`)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = (ROOT / "scripts" / "release-gate.sh").read_text(encoding="utf-8")
RUN_GATE = ROOT / "scripts" / "run-gate.sh"
COMMANDS = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
BASH = shutil.which("bash")
linux = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs bash on Linux (the gate runs in WSL)")

START = "# ---------------------------------------------------------------- scheduler\n"


def _q(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def run_gate_tail(tmp_path: Path, jobs: list[tuple[str, str]]):
    """jobs: (id, command) run as 1-slot jobs. Returns (exit code, stdout)."""
    assert START in GATE
    lines = ["set -uo pipefail", "GATE_JOBS=4 GATE_MARKET_HOURS=0 GATE_ORCH_SHARDS=1 sha=fake0000 _jobsecs=",
             f'ROOT="{tmp_path}/root"; RES="$ROOT/res"; TMPS="$ROOT/tmp"; mkdir -p "$RES" "$TMPS"',
             'fail() { echo "$1" >>"$FAILED_FILE"; }',
             "declare -A JW=() JD=() JC=() JL=() JS=() JT0=() JT1=() PIDJ=() JNICE=() JE=() SPLIT=() SPLITCMD=() SHARDED=()",
             "ORDER=(); FAIL_ORDER=(); T_START=$(date +%s)"]
    for jid, cmd in jobs:
        lines += [f"ORDER+=({jid}); JW[{jid}]=1; JD[{jid}]=''; JS[{jid}]=pending; JL[{jid}]={jid}", f"JC[{jid}]={_q(cmd)}"]
    script = "\n".join(lines) + "\n" + GATE[GATE.index(START):]
    out = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
    return out.returncode, out.stdout + out.stderr


@linux
def test_gate_fail_closed_passes_when_every_job_reports(tmp_path):
    rc, out = run_gate_tail(tmp_path, [("a", 'echo "[PASS] a — 3 passed"'), ("b", 'echo "[SKIP] b — no tests"')])
    assert rc == 0 and "RELEASE GATE PASSED for fake0000" in out, out
    assert "Jobs reported: 2 of 2 registered" in out


@linux
def test_gate_fail_closed_a_missing_result_file_is_a_failure(tmp_path):
    # d37fdbf2: the work dir's res/ disappeared mid-run (a /tmp cleanup); the job's marker and failed list are gone
    rc, out = run_gate_tail(tmp_path, [("a", 'echo "[PASS] a — 3 passed"'),
                                       ("b", 'echo "[PASS] b — 1 passed"; rm -rf "$RES"')])
    assert rc == 1 and "RELEASE GATE FAILED" in out, out
    assert "PASSED" not in out.split("Jobs reported")[-1]
    assert "b-no-result" in out


@linux
def test_gate_fail_closed_a_fail_line_fails_the_verdict(tmp_path):
    # a suite printed [FAIL] but never recorded its name (the case the old verdict let through)
    rc, out = run_gate_tail(tmp_path, [("a", 'echo "[PASS] a — 3 passed"'), ("b", 'echo "[FAIL] b — 2 failed"')])
    assert rc == 1 and "RELEASE GATE FAILED for fake0000: b-fail-line" in out, out


@linux
def test_gate_fail_closed_a_suite_that_prints_no_verdict_fails(tmp_path):
    rc, out = run_gate_tail(tmp_path, [("a", 'echo "[PASS] a — 3 passed"'), ("b", "true")])
    assert rc == 1 and "b-no-verdict" in out, out


@linux
def test_gate_fail_closed_recorded_failures_still_fail(tmp_path):
    rc, out = run_gate_tail(tmp_path, [("a", 'echo "[FAIL] a"; fail a-suite')])
    assert rc == 1 and "RELEASE GATE FAILED for fake0000: a-suite" in out, out


@linux
def test_gate_fail_closed_browser_panels_need_every_status(tmp_path):
    body = re.search(r"^ui_aggregate\(\) \{.*?^\}\n", GATE, re.S | re.M).group(0)
    res = tmp_path / "res"
    res.mkdir()
    (res / "ui-one.status").write_text("ok\n")

    def agg(count: int):
        script = (f'set -u; shopt -s nullglob; RES="{res}"; FAILED_FILE="{tmp_path}/failed"; '
                  'fail() { echo "$1" >>"$FAILED_FILE"; }\n' + body + f"ui_aggregate {count}")
        return subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=20).stdout

    assert agg(1).startswith("[PASS]")
    assert agg(2).startswith("[FAIL]")          # one of two scripts left no status (old: PASS)
    shutil.rmtree(res); res.mkdir()
    assert agg(2).startswith("[FAIL]")          # none at all (old: PASS, the glob matched nothing)


def test_gate_fail_closed_work_dir_is_off_shared_tmp():
    assert "mktemp -d /tmp/release-gate" not in GATE
    assert 'mktemp -d "$GATE_RUNS/run.XXXXXX"' in GATE and 'echo "$$" >"$ROOT/gate.pid"' in GATE
    text = RUN_GATE.read_text(encoding="utf-8")
    assert "$(ls -td /tmp/release-gate" not in text        # freed "the newest" dir: another gate's
    assert "GATE_ROOT_FILE=" in text and "flock -n 9" in text
    assert "rm -rf /tmp/release-gate" not in COMMANDS
    assert "run-gate.sh --cleanup" in COMMANDS


@linux
def test_gate_fail_closed_cleanup_keeps_a_running_gate(tmp_path):
    runs, legacy, shm = tmp_path / "runs", tmp_path / "legacy", tmp_path / "shm"
    for d in (runs, legacy, shm):
        d.mkdir()
    fake = tmp_path / "bin" / "release-gate.sh"
    fake.parent.mkdir()
    fake.write_text("sleep 60\n")
    live = subprocess.Popen([BASH, str(fake)])
    try:
        (runs / "run.live").mkdir(); (runs / "run.live" / "gate.pid").write_text(f"{live.pid}\n")
        (runs / "run.dead").mkdir(); (runs / "run.dead" / "gate.pid").write_text("999999\n")
        (legacy / "release-gate.old").mkdir()
        busy = legacy / "release-gate.busy"; busy.mkdir()
        holder = subprocess.Popen(["sleep", "60"], cwd=busy)          # an old-script gate's job running in it
        (shm / "gate-dead.log").write_text("x")
        log = shm / "gate-live.log"
        writer = subprocess.Popen([BASH, "-c", f'exec 3>>"{log}"; sleep 60'])
        try:
            deadline = time.time() + 10
            while not log.exists() and time.time() < deadline:
                time.sleep(0.05)
            env = dict(os.environ, GATE_RUNS=str(runs), GATE_LEGACY_TMP=str(legacy), GATE_SHM=str(shm))
            out = subprocess.run([BASH, str(RUN_GATE), "--cleanup"], capture_output=True, text=True, env=env, timeout=120)
            assert out.returncode == 0, out.stdout + out.stderr
            assert (runs / "run.live").is_dir() and busy.is_dir() and log.exists()
            assert not (runs / "run.dead").exists() and not (legacy / "release-gate.old").exists()
            assert not (shm / "gate-dead.log").exists()
        finally:
            holder.kill(); writer.kill()
    finally:
        live.kill()
