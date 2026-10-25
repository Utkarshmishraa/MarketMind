"""T-1466: 'System status source timeout: source http_5xx, timeout s 2.0' (decisions, 23 Oct 14:47:17 IST).

Root cause: the http_5xx source read Operations.summary(), which first FLUSHES the queued telemetry into SQLite (a
write that waits on the writer thread's lock and the SQLite write lock) before its read. The read itself takes ~15 ms
on a full market hour (7,786 rows, measured on the live copy 23 Oct); the write is what can outlast the 2 s budget
under market-hour load (that minute the Desk refresh took 1.3-2.2 s and a 150 s slow pass ran). The warning named
neither how long the read had run nor its real duration. Now the status source reads without the write, the timeout
line says how long it ran and that the source is UNAVAILABLE until a later refresh, and a read that finishes late
logs its measured duration.
"""
from __future__ import annotations

import asyncio
import logging
import threading

from orchestrator import operations as ops_module
from orchestrator import system_status as ss
from orchestrator.operations import Operations
from orchestrator.storage import Repository


def test_t1466_status_5xx_source_does_not_write_telemetry(tmp_path, monkeypatch):
    repo = Repository(tmp_path / "ops.db")
    ops = Operations(repo, {})
    flushes = []
    monkeypatch.setattr(ops.writer, "flush", lambda: flushes.append(1) or 0)
    monkeypatch.setattr(ops_module, "_kite_usage", lambda *a, **k: {})  # T-1554 added insight_base

    class Cfg:
        freshness_seconds, server_kite_env_file, insight_data_url = 60, tmp_path / "none.env", None

    class Manager:
        client = None

        def zerodha_credentials(self):
            return None, None

    class Supervisor:
        def states(self):
            return {}

    status = ss.wire(supervisor=Supervisor(), repo=repo, manager=Manager(), operations=ops, config=Cfg())
    http_5xx = next(s for s in status.sources if s.name == "http_5xx")
    http_5xx.fn()
    assert flushes == []          # old code: Operations.summary() flushed (a SQLite write) on every status refresh
    ops.summary()
    assert flushes == [1]         # the Operations page still flushes before it reads


def test_t1466_timeout_names_run_time_and_logs_the_measured_duration_when_the_read_ends(caplog):
    release, ended = threading.Event(), threading.Event()
    ticks = iter([100.0, 102.5, 107.25])   # read starts, timeout fires 2.5 s in, the read ends 7.25 s in

    def slow():
        release.wait(30)
        return {"status": ss.OK, "observed_at": None}
    source = ss.Source("http_5xx", slow, monotonic=lambda: next(ticks))
    original = source._run_blocking

    def run_and_mark():
        try:
            return original()
        finally:
            ended.set()
    source._run_blocking = run_and_mark

    async def run():
        out = await source.read(2.0)
        release.set()
        return out
    with caplog.at_level(logging.WARNING, logger="orchestrator.system_status"):
        try:
            result = asyncio.run(run())
        finally:
            release.set()
        assert ended.wait(5)
    assert result["status"] == ss.UNAVAILABLE and result["reason"] == "did not answer within 2 s"
    messages = [r.getMessage() for r in caplog.records]
    timeout = next(m for m in messages if m.startswith("system_status_source_timeout"))
    assert "source=http_5xx timeout_s=2 ran_s=2.5" in timeout and "UNAVAILABLE until a later refresh" in timeout
    # old code: no line ever said how long the read really took
    assert "system_status_source_late source=http_5xx took_s=7.2 timeout_s=2" in messages
