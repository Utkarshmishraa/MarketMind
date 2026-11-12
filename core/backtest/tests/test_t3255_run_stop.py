"""T-3255: a SIGTERM stops a whole backtest run, not only its worker pool, and a rebuild never outlives its own end.

8 Nov 2026: a SIGTERM to a backtest run left it running; the pool part is test_t3255_pool_sigterm.py. Outside the pool's
window (the after-close job's single-worker replay, the run-lock wait, the cache writes) the default action killed the
process with no line in the log, and a stale-cache rebuild left its progress RUNNING. And a rebuild started before
08:15 on a trading day kept a plain (non-daemon) timer: a rebuild that finished at night stayed alive until 08:15, then
rewrote its FINISHED progress to STOPPED and signalled its own process group. Child processes with a fake replay; no
data, no backtest, no Docker.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

from backtest.core import cli, run_wait, stale_check

CORE = Path(__file__).resolve().parents[2]

RUN_CHILD = textwrap.dedent("""
    import os, signal, sys, time
    from pathlib import Path
    from backtest.core import run_wait

    def replay(args):   # the single-worker replay of the after-close job: no pool, so no pool handler
        print("1/2 NIFTY: 3 trades", flush=True)
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(30)
        return 0

    sys.exit(run_wait.run(["run", "--gate", "--workers", "1"], None, 0.0, root=Path(sys.argv[1]), config={},
                          main=replay))
""")

REBUILD_CHILD = textwrap.dedent("""
    import os, signal, sys, time
    from pathlib import Path
    from backtest.core import cli, stale_check

    stale_check.in_live_window = lambda: False
    stale_check.seconds_until_live_window = lambda: None

    def replay(args):
        print("1/2 NIFTY: 3 trades", flush=True)
        os.kill(os.getpid(), signal.SIGTERM)   # docker stop / the jobs timeout
        time.sleep(30)
        return 0

    cli.main = replay
    sys.exit(stale_check._rebuild(Path(sys.argv[1]), {"version": "v-new", "built_for": "v-old"}, ["run", "--gate"],
                                  stop=lambda: None, watch_start=False))
""")


def _child(code: str, root: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(CORE)}
    return subprocess.run([sys.executable, "-c", code, str(root)], env=env, capture_output=True, text=True,
                          timeout=60, start_new_session=True)


def test_a_sigterm_outside_the_pool_stops_the_run_with_one_line_and_frees_the_run_lock(tmp_path):
    done = _child(RUN_CHILD, tmp_path)
    assert done.returncode == 128 + signal.SIGTERM, (done.returncode, done.stdout, done.stderr)
    assert "backtest run stopped by signal 15" in done.stderr
    assert run_wait.lock_free(tmp_path)


def test_a_sigterm_during_a_rebuild_marks_its_progress_stopped_with_the_reason(tmp_path):
    done = _child(REBUILD_CHILD, tmp_path)
    assert done.returncode == 128 + signal.SIGTERM, (done.returncode, done.stdout, done.stderr)
    progress = json.loads(stale_check.progress_path(tmp_path).read_text(encoding="utf-8"))
    assert progress["state"] == "STOPPED" and progress["reason"] == "stopped by signal 15"
    assert progress["fo"] == {"done": 1, "total": 2}
    assert stale_check.rebuild_progress(tmp_path) is None     # readers no longer show it as running
    assert run_wait.lock_free(tmp_path)


def test_a_rebuild_finished_before_the_open_does_not_wait_for_0815(tmp_path, monkeypatch):
    monkeypatch.setattr(stale_check, "in_live_window", lambda: False)
    monkeypatch.setattr(stale_check, "seconds_until_live_window", lambda: 3600.0)   # 07:15 on a trading day

    def replay(args):
        print("1/1 NIFTY: 3 trades")
        return 0
    monkeypatch.setattr(cli, "main", replay)
    before = set(threading.enumerate())
    try:
        code = stale_check._rebuild(tmp_path, {"version": "v-new", "built_for": "v-old"}, ["run", "--gate"],
                                    stop=lambda: None, watch_start=False)
        left = [t for t in threading.enumerate() if t not in before and t.is_alive() and not t.daemon]
    finally:   # on the old code the timer would hold this test process until it fired
        for t in set(threading.enumerate()) - before:
            if isinstance(t, threading.Timer):
                t.cancel()
    assert code == 0
    assert left == []      # nothing keeps the finished rebuild's process alive
    progress = json.loads(stale_check.progress_path(tmp_path).read_text(encoding="utf-8"))
    assert progress["state"] == "FINISHED"
