"""T-2883 (live Thu 5 Nov 2026): with Ollama stopped every Desk AI note read "generation unavailable: no installed local
model ... LOCAL_ONLY forbids cloud escalation" and nothing in the answer told a caller that the runtime was down rather
than no model fitting. Now an answer whose model runtime did not answer carries data_quality.runtime = NO_RUNTIME (the
operations summary's runtime state, one name), so the Orchestrator can say "AI is off: start it on System".
Old code: no runtime mark. SIMULATED transport; no model, no network."""
import httpx
import pytest

from aiad.api.operations_summary import RUNTIME_DOWN as SUMMARY_STATE
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.providers.ollama_discovery import RUNTIME_DOWN
from aiad.storage.db import connect, migrate
from tests.test_agent import capture_handler
from tests.test_phase2 import ollama, snap


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def req():
    return IntelligenceRequest(domain="text", task="generate",
                               context={"purpose": "desk_explain", "prompt": "Explain: SIMULATED idea."})


def refused(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)   # nothing listens on :11434


def test_an_answer_with_the_runtime_down_says_so(conn):
    r = run_intelligence(req(), conn, transport=httpx.MockTransport(refused), snap=snap(12), providers=["local"])
    assert r.status == "unavailable" and r.data_quality["runtime"] == RUNTIME_DOWN == SUMMARY_STATE == "NO_RUNTIME"
    assert any(w.startswith("generation unavailable:") for w in r.warnings)   # the detail stays for the record


def test_an_answer_with_the_runtime_up_has_no_runtime_mark(conn):
    t = ollama(capture_handler(["Breadth was mixed; banks lagged."], []))
    r = run_intelligence(req(), conn, transport=t, snap=snap(12), providers=["local"])
    assert r.status == "ok" and "runtime" not in r.data_quality
