"""T-3135 (owner 6 Nov 15:43: the Ideas and alerts monitor incident; batch-health 8.6 s, status 3.7 s at once).

Root cause, live 9-11 Nov: event_loop_blocked 2.1-2.4 s with the culprit ``operations.py flush`` called from
``batch_health.state_fingerprint`` by the System views' worker, on the event loop: the fingerprint flushed the queued
telemetry (a SQLite write that waits on the writer thread's lock and the write lock), so every read of the service
stalled together. The fingerprint now reads the incident log without writing; the writer thread flushes on its own.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

from ideas import batch_health
from ideas.operations import Operations
from ideas.storage import Repository


def _ops(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    calls = {"flush": 0}
    real = ops.writer.flush

    def counted():
        calls["flush"] += 1
        return real()
    ops.writer.flush = counted
    return ops, calls


def _view(monkeypatch, tmp_path, state):
    """T-3004: the fingerprint finds the state file through the jobs-written scheduler view."""
    from shared.contracts import scheduler_view
    view = scheduler_view.View(jobs=(), advisory=frozenset(), days={}, backtest_ready=None, state_file=state,
                               chain_file=tmp_path / "chain" / "latest.json")
    monkeypatch.setattr(scheduler_view, "read", lambda _now: view)


def test_the_jobs_fingerprint_never_flushes_the_telemetry_queue(tmp_path, monkeypatch):
    state = tmp_path / "state.json"
    state.write_text("{}")
    _view(monkeypatch, tmp_path, state)
    ops, calls = _ops(tmp_path)
    batch_health.state_fingerprint(ops, SimpleNamespace(loaded=lambda day: True))
    assert calls["flush"] == 0


def test_the_fingerprint_does_not_wait_while_the_writer_holds_its_flush_lock(tmp_path, monkeypatch):
    """The live stall: the writer thread was mid-write; the loop's flush waited for its lock."""
    state = tmp_path / "state.json"
    state.write_text("{}")
    _view(monkeypatch, tmp_path, state)
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    done = threading.Event()
    with ops.writer._flush_lock:   # the writer thread's write in progress
        worker = threading.Thread(target=lambda: (batch_health.state_fingerprint(ops, None), done.set()), daemon=True)
        worker.start()
        assert done.wait(5), "state_fingerprint waited on the telemetry writer's lock"


def test_a_plain_read_still_flushes_so_accepted_rows_are_readable_at_once(tmp_path):
    ops, calls = _ops(tmp_path)
    ops.events(["batch_job_failed"], limit=1)
    assert calls["flush"] == 1
