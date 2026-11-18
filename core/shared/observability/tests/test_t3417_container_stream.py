"""T-3417: a process started by hand in a container (docker exec) also writes its log lines and printed results to the
container's own stdout / stderr (PID 1's, what `docker logs` shows), exactly once."""
import io
import logging
import sys

import pytest

from shared.observability import container_stream
from shared.observability.client import JsonLineHandler


class Terminal(io.StringIO):   # the caller's terminal of a `docker exec`: no descriptor shared with PID 1
    def fileno(self):
        raise io.UnsupportedOperation("no fileno")


@pytest.fixture
def proc(tmp_path, monkeypatch):
    fd = tmp_path / "fd"
    fd.mkdir()
    (fd / "1").write_bytes(b"")
    (fd / "2").write_bytes(b"")
    yield fd
    container_stream.unmirror()


def _terminal(monkeypatch):
    """Set inside the test body: pytest's own capture swaps sys.stdout between fixture setup and the test call."""
    out, err = Terminal(), Terminal()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    return out, err


def _record(text):
    return logging.LogRecord("jobs.runner", logging.INFO, __file__, 1, text, (), None)


def test_a_manual_run_writes_each_log_record_and_printed_line_to_pid_1_exactly_once(proc, monkeypatch):
    fd, (out, err) = proc, _terminal(monkeypatch)
    monkeypatch.setenv("MIA_LOG_FORMAT", "text")
    assert container_stream.mirror_to_container(str(fd), pid=4242, environ={}) == ["stdout", "stderr"]
    assert container_stream.mirror_to_container(str(fd), pid=4242, environ={}) == []   # idempotent: never twice
    JsonLineHandler("BATCH_SCHEDULER").emit(_record("backtest run started"))
    print("backtest_run 2026-11-12: SUCCEEDED attempts=1")
    container_stream.unmirror()
    logged = (fd / "2").read_text(encoding="utf-8")
    assert logged == err.getvalue() == "INFO  Backtest run started\n"   # once, in the loop's console format
    assert (fd / "1").read_text(encoding="utf-8") == "backtest_run 2026-11-12: SUCCEEDED attempts=1\n" == out.getvalue()


def test_bytes_relayed_through_the_buffer_are_mirrored_too(tmp_path, monkeypatch):
    # jobs.runner copies a job's stderr into sys.stderr.buffer
    fd = tmp_path / "fd"
    fd.mkdir()
    (fd / "1").write_bytes(b"")
    (fd / "2").write_bytes(b"")
    raw = io.BytesIO()
    err = io.TextIOWrapper(raw, encoding="utf-8")
    monkeypatch.setattr(sys, "stderr", err)
    try:
        assert "stderr" in container_stream.mirror_to_container(str(fd), pid=4242, environ={})
        sys.stderr.buffer.write(b"INFO  job line\n")
    finally:
        container_stream.unmirror()
    assert (fd / "2").read_bytes() == b"INFO  job line\n" == raw.getvalue()


def test_pid_1_writes_its_lines_once(proc, monkeypatch):
    fd, (out, _) = proc, _terminal(monkeypatch)
    assert container_stream.mirror_to_container(str(fd), pid=1, environ={}) == []
    print("one line")
    assert out.getvalue() == "one line\n" and (fd / "1").read_bytes() == b""


def test_a_stream_that_already_is_pid_1s_is_not_mirrored(tmp_path, monkeypatch):
    # a child of the jobs loop inherits PID 1's stdout: same file, so no second copy
    fd = tmp_path / "fd"
    fd.mkdir()
    (fd / "2").write_bytes(b"")
    shared = open(fd / "1", "w", encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", shared)
    monkeypatch.setattr(sys, "stderr", Terminal())
    try:
        assert container_stream.mirror_to_container(str(fd), pid=4242, environ={}) == ["stderr"]
    finally:
        container_stream.unmirror()
        shared.close()


def test_a_run_redirected_into_pid_1s_stdout_writes_each_line_once(tmp_path, monkeypatch):
    """16 Nov 2026 06:47 IST: a rebuild started as `docker exec ... > /proc/1/fd/1 2>&1` printed every log line twice
    in docker logs jobs: its stderr (on PID 1's stdout) was also mirrored to PID 1's stderr."""
    fd = tmp_path / "fd"
    fd.mkdir()
    (fd / "2").write_bytes(b"")
    both = open(fd / "1", "w", encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", both)
    monkeypatch.setattr(sys, "stderr", both)
    monkeypatch.setenv("MIA_LOG_FORMAT", "text")
    try:
        assert container_stream.mirror_to_container(str(fd), pid=4242, environ={}) == []
        JsonLineHandler("BATCH_SCHEDULER").emit(_record("batch plan"))
        both.flush()
    finally:
        container_stream.unmirror()
        both.close()
    assert (fd / "1").read_text(encoding="utf-8") == "INFO  Batch plan\n" and (fd / "2").read_bytes() == b""


def test_a_relayed_job_is_left_to_the_parent_on_both_streams(proc, monkeypatch):
    # 18 Nov 2026 07:05: every progress line of the rebuild ("72/319 GLENMARK: 321 trades") twice in docker logs: the runner
    # pipes a job's stdout as well since T-3647, but the child still mirrored its stdout to PID 1 beside the relay.
    fd, _ = proc, _terminal(monkeypatch)
    env = {container_stream.RELAYED_ENV: "1"}
    assert container_stream.mirror_to_container(str(fd), pid=4242, environ=env) == []


def test_an_unwritable_target_is_silent(tmp_path, monkeypatch):
    fd = tmp_path / "fd"
    (fd / "1").mkdir(parents=True)   # cannot be opened for writing
    (fd / "2").mkdir()
    out = Terminal()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", Terminal())
    assert container_stream.mirror_to_container(str(fd), pid=4242, environ={}) == []
    monkeypatch.setattr(container_stream.os, "access", lambda path, mode: False)   # no write permission
    assert container_stream.mirror_to_container(str(fd), pid=4242, environ={}) == []
    print("still here")
    assert out.getvalue() == "still here\n" and sys.stdout is out


def test_a_missing_target_is_silent(proc, tmp_path, monkeypatch):
    out, _ = _terminal(monkeypatch)
    assert container_stream.mirror_to_container(str(tmp_path / "nothing"), pid=4242, environ={}) == []
    print("still here")
    assert out.getvalue() == "still here\n"


def test_outside_a_container_the_real_proc_path_is_never_used(proc, monkeypatch):
    _terminal(monkeypatch)
    monkeypatch.setattr(container_stream.os.path, "exists", lambda p: False if p == "/.dockerenv" else True)
    assert container_stream.mirror_to_container(pid=4242, environ={}) == []


def test_the_jobs_runner_marks_a_jobs_stderr_as_relayed(monkeypatch):
    # it copies the job's stderr into its own (mirrored) stderr: the job must not mirror it a second time
    from jobs import runner
    seen = {}

    class Stop(Exception):
        pass

    def popen(argv, **kwargs):
        seen.update(kwargs["env"])
        raise Stop

    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    with pytest.raises(Stop):
        runner.subprocess_executor(type("Job", (), {"module": "jobs.noop"})(), [], 5)
    assert seen[container_stream.RELAYED_ENV] == "1"


class Wrapper(io.TextIOBase):   # backtest.core.stale_check.ProgressWriter: wraps stdout during a stale-cache rebuild
    def __init__(self, stream):
        super().__init__()
        self.stream = stream

    def write(self, text):
        return self.stream.write(text)

    def fileno(self):
        return self.stream.fileno()


def test_a_wrapped_mirrored_stream_is_not_mirrored_a_second_time(proc, monkeypatch):
    """T-3483 (owner 13 Nov: '193/224 SRF: 51 trades193/224 SRF: 51 trades' then blank lines in docker logs jobs):
    the rebuild (docker exec) mirrored stdout, wrapped it in its progress writer, then backtest.core.cli asked to
    mirror again; the old check saw no _Tee on top and mirrored a second time, so PID 1 got every line twice."""
    fd, (out, _err) = proc, _terminal(monkeypatch)
    assert container_stream.mirror_to_container(str(fd), pid=4242, environ={}) == ["stdout", "stderr"]
    monkeypatch.setattr(sys, "stdout", Wrapper(sys.stdout))
    assert container_stream.mirror_to_container(str(fd), pid=4242, environ={}) == []
    print("193/224 SRF: 51 trades")
    container_stream.unmirror()
    assert (fd / "1").read_text(encoding="utf-8") == "193/224 SRF: 51 trades\n" == out.getvalue()
