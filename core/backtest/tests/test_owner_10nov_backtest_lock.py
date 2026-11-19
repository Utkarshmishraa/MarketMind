"""Owner 10 Nov 2026 (System fixes): backtest_run and backtest_stale_rebuild FAILED on 9 Nov: a deploy's one-worker rebuild
still held .backtest-run.lock after the chain's 60 min budget, and a second deploy started a second rebuild. Now the chain
step joins a rebuild that is still advancing, a rebuild never starts while another run holds the lock, and the rebuild
workers follow the one workers rule (no one-worker override). Each test fails on the old code. Fake clocks, tmp folders."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
import yaml

from backtest.core import run_wait, stale_check
from backtest.core.cli import single_run_lock

ROOT = Path(__file__).resolve().parents[3]
SESSION = date(2026, 11, 9)


class Held:
    def __init__(self, root: Path, release_at: float | None):
        self.handle, self.release_at, self.t, self.waits = single_run_lock(root), release_at, 0.0, []

    def now(self) -> float:
        return self.t

    def wait(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.t += seconds
        if self.release_at is not None and self.t >= self.release_at and self.handle is not None:
            self.handle.close()
            self.handle = None


def test_the_chain_step_joins_a_rebuild_that_keeps_advancing_past_its_budget(tmp_path, monkeypatch):
    h = Held(tmp_path, release_at=80 * 60.0)               # a rebuild ending 20 min past the 60 min budget
    monkeypatch.setattr(run_wait, "rebuild_advancing", lambda root: True)
    monkeypatch.setattr(run_wait, "current_for", lambda root, config, session: (True, "current", {"cells": 1}))
    monkeypatch.setattr(run_wait, "holder_line", lambda root: "a stale-cache rebuild")
    calls = []
    try:
        code = run_wait.run(["run", "--gate"], SESSION, 3600.0, root=tmp_path, config={}, now=h.now, wait=h.wait,
                            main=lambda argv: calls.append(argv) or 0)
    finally:
        if h.handle is not None:
            h.handle.close()
    assert code == 0 and calls == []                       # joined, then found current: no second run, no FAILED
    assert 3600.0 < h.t <= run_wait.JOIN_MAX_SECONDS


def test_a_stalled_holder_is_not_joined_past_the_budget(tmp_path, monkeypatch):
    h = Held(tmp_path, release_at=None)
    monkeypatch.setattr(run_wait, "rebuild_advancing", lambda root: False)
    try:
        code = run_wait.run(["run", "--gate"], SESSION, 3600.0, root=tmp_path, config={}, now=h.now, wait=h.wait,
                            main=lambda argv: 0)
    finally:
        h.handle.close()
    assert code == run_wait.EXIT_LOCK_BUSY and h.t == pytest.approx(3600.0)


def test_no_second_rebuild_while_another_run_holds_the_lock(tmp_path, monkeypatch, capsys):
    holder = single_run_lock(tmp_path)
    monkeypatch.setattr(stale_check, "status", lambda: {"state": "STALE", "reason": "code changed", "version": "v"})
    monkeypatch.setattr(stale_check, "rebuild_running", lambda: False)   # its gate run row is not written yet
    monkeypatch.setattr(stale_check, "in_live_window", lambda: False)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))   # T-4136: never a stand-in a lazily imported module copies
    ran = []
    monkeypatch.setattr(run_wait, "run", lambda *a, **k: ran.append(a) or 1)
    try:
        assert stale_check.main(["--rebuild"]) == 0
    finally:
        holder.close()
    assert ran == [] and "another backtest run is already building the same results" in capsys.readouterr().out


def test_the_rebuild_workers_follow_the_one_rule():
    jobs = yaml.safe_load((ROOT / "core" / "config" / "batches.yaml").read_text(encoding="utf-8"))
    rows = jobs["jobs"] if isinstance(jobs, dict) and "jobs" in jobs else jobs
    stale = next(j for j in rows if isinstance(j, dict) and j.get("name") == "backtest_stale_rebuild")
    assert "--workers" not in stale["args"]
    deploy = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert "MIA_BACKTEST_WORKERS=1" not in deploy
