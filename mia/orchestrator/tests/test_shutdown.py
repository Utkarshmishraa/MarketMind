"""T-223: the Orchestrator must stop within a few seconds of SIGTERM, not wait for systemd's 20 s SIGKILL."""
import asyncio
import os
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator import aiad_validation as av
from orchestrator.api import create_app
from orchestrator.events import DecisionEvents
from orchestrator.operations import Operations
from market_observability.supervisor import stop_tasks
from orchestrator.tests.test_runtime import make_settings

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

MIA_ROOT = Path(__file__).resolve().parents[2]


def test_decision_stream_ends_when_closed():
    async def run():
        events = DecisionEvents()
        stream = events.stream()
        assert await stream.__anext__() == ': connected\n\n'
        events.publish({"decision": "NO_TRADE"})
        assert (await stream.__anext__()).startswith('event: decision')
        events.close()
        with pytest.raises(StopAsyncIteration):
            await asyncio.wait_for(stream.__anext__(), timeout=1)
        assert events.listeners == set()
        # A stream opened after close ends immediately instead of holding the stop.
        with pytest.raises(StopAsyncIteration):
            await events.stream().__anext__()
    asyncio.run(run())


def test_stop_tasks_is_bounded_even_for_a_worker_that_ignores_cancel():
    async def run():
        async def cooperative():
            while True:
                await asyncio.sleep(300)

        async def stubborn():  # e.g. a worker that cleans up slowly after cancel
            try:
                await asyncio.sleep(300)
            except asyncio.CancelledError:
                await asyncio.sleep(1.0)

        tasks = [asyncio.create_task(cooperative()), asyncio.create_task(stubborn())]
        await asyncio.sleep(0)
        started = time.monotonic()
        pending = await stop_tasks(tasks, timeout=0.3)
        elapsed = time.monotonic() - started
        assert elapsed < 0.9 and tasks[0].cancelled() and pending == {tasks[1]}
        await tasks[1]
    asyncio.run(run())


def test_app_lifespan_shutdown_is_quick_with_fake_workers(tmp_path, monkeypatch):
    started = threading.Event()

    async def fake_batch(self):  # stands in for the probe loop; no network
        started.set()
        while True:
            await asyncio.sleep(300)

    monkeypatch.setattr(Operations, "batch", fake_batch)
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    client = TestClient(create_app(make_settings(tmp_path / "orchestrator.sqlite3", insight=False)))
    client.__enter__()
    assert started.wait(5)
    began = time.monotonic()
    client.__exit__(None, None, None)
    assert time.monotonic() - began < 5


def test_in_flight_aiad_poll_stops_on_shutdown():
    polls = []

    def handler(request):
        if request.method == "POST":
            return httpx.Response(202, json={"job_id": "j1"})
        polls.append(request.url.path)
        return httpx.Response(200, json={"status": "running"})

    client = httpx.Client(base_url="http://aiad.test", transport=httpx.MockTransport(handler))
    errors = []

    def call():
        try:
            av._call({"token": "t", "url": "http://aiad.test"}, {"capability": "x"}, client)
        except TimeoutError as exc:
            errors.append(str(exc))

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    time.sleep(0.2)
    began = time.monotonic()
    av.shutdown()
    worker.join(timeout=5)
    try:
        assert not worker.is_alive() and time.monotonic() - began < 2
        assert errors == ["Orchestrator shutting down"] and polls == []
    finally:
        av._stop.clear()
    # The worker resumes for the next app (tests start and stop many apps in one process).
    assert av._executor.submit(lambda: 7).result(timeout=5) == 7


def test_aiad_worker_thread_never_blocks_interpreter_exit():
    av._executor.submit(lambda: None).result(timeout=5)
    assert av._executor._thread is not None and av._executor._thread.daemon


_SERVER = textwrap.dedent("""
    import asyncio, sys
    from pathlib import Path
    import uvicorn
    from orchestrator.api import create_app
    from orchestrator.operations import Operations
    from orchestrator.tests.test_runtime import make_settings

    async def fake_batch(self):  # no probes of the live services on this machine
        while True:
            await asyncio.sleep(300)

    Operations.batch = fake_batch
    app = create_app(make_settings(Path(sys.argv[1]), insight=False))
    uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(sys.argv[2]), log_level="warning")).run()
""")


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM delivery is POSIX-only")
def test_sigterm_with_an_open_event_stream_stops_promptly(tmp_path):
    """A throwaway uvicorn on a free loopback port (never the live :8001) with an SSE client attached."""
    script = tmp_path / "server.py"
    script.write_text(_SERVER)
    port = _free_port()
    env = {**os.environ, "PYTHONPATH": str(MIA_ROOT), "IDEAS_WORKER_ENABLED": "false",
           "CONTRACT_FACTS_WORKER_ENABLED": "false", "APPROVAL_INBOX_URL": "", "AIAD_CLIENT_TOKEN": "",
           "MARKET_TELEMETRY_URL": f"http://127.0.0.1:{port}/api/operations/events"}
    proc = subprocess.Popen([sys.executable, str(script), str(tmp_path / "orchestrator.sqlite3"), str(port)],
                            cwd=MIA_ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    sock = None
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=1)
                break
            except OSError:
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError(proc.stdout.read().decode(errors="replace"))
                time.sleep(0.2)
        sock.settimeout(10)
        sock.sendall(b"GET /api/orchestrator/events HTTP/1.1\r\nHost: 127.0.0.1\r\nAccept: text/event-stream\r\n\r\n")
        received = b""
        while b": connected" not in received:
            chunk = sock.recv(4096)
            assert chunk, received
            received += chunk
        began = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=15)
        assert time.monotonic() - began < 5, proc.stdout.read().decode(errors="replace")
    finally:
        if sock:
            sock.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
