"""T-3288 (in-app timing 9 Nov 19:06: /operations/batches 573 ms; 11 Nov 05:28: 883 ms): every Jobs read asked the AI
service for its job list while it waited. Counting test: AI service calls on the reader's path. Fake AI service, pinned
clock, no network."""
import sys
import threading
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parents[2]
if str(CORE_ROOT) not in sys.path:
    sys.path.append(str(CORE_ROOT))

import httpx  # noqa: E402

from src.core import swr  # noqa: E402
from src.services import ai_gateway, development_workspace, knowledge_client  # noqa: E402


def test_jobs_reads_are_kept_and_a_stale_answer_is_served_while_one_read_replaces_it(monkeypatch):
    calls, gate = [], threading.Event()

    def fake(method, path, **_):
        calls.append(path)
        if len(calls) > 1:
            gate.wait(5)   # the AI service is slow (starting after the night rest)
        return httpx.Response(200, json={"jobs": [{"id": "aiad-news", "status": "OK", "run": len(calls)}]},
                              request=httpx.Request(method, "http://ai" + path))
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "test-token")
    monkeypatch.setattr(ai_gateway, "request", fake)
    monkeypatch.setattr(knowledge_client, "_JOBS", None)

    def ids():
        return {job["id"]: job for job in development_workspace.batch_snapshot()["jobs"]}
    first = ids()
    for _ in range(4):
        assert ids()["aiad-news"] == first["aiad-news"]
    assert len(calls) == 1                       # old code: five reads, five AI service calls
    later = swr.time.monotonic() + knowledge_client.JOBS_FRESH_SECONDS + 1
    knowledge_client._JOBS._clock = lambda: later   # past the fresh window, inside the stale one
    done = []
    reader = threading.Thread(target=lambda: done.append(ids()))
    reader.start()
    reader.join(2)
    answered = bool(done)
    gate.set()
    reader.join(5)
    assert answered                              # served at once while the AI service was still slow
    assert done[0]["aiad-news"]["run"] == 1      # the kept answer (the AI service's own run fields)
