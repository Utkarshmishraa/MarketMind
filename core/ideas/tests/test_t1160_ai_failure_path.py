"""T-1160: the deterministic idea path gives the same result whether ai is healthy, down, slow or answers garbage.

One live pass (SIMULATED idea, fixed clock) runs through the real IdeaStore: screen verdicts, the inbox rows the owner
sees and the stored idea are compared across the ai modes; only the advisory ai_validations row differs. ai is
called only after the inbox row exists (no inference before the gate), a slow ai never delays the pass, and a later
answer after an outage is recorded on its own row (the outage row stays UNAVAILABLE). No network, no Kite, no orders."""
from __future__ import annotations

import threading
import time

import httpx
import pytest

from ideas import ai_validation as av
from ideas.ideas.store import IdeaStore
from ideas.tests.test_monitor_links import at, make_idea
from ideas.tests.test_t1315_contract_owner import _pass

pytestmark = pytest.mark.timing   # a hung ai must not delay the pass: asserted as a wall-clock bound

HEALTHY = {"status": "ok", "data_quality": {"level": "LIVE_FRESH"}, "model_path": [{"model_id": "qwen3:8b"}],
           "result": {"summary": "SIMULATED", "drivers": [], "contradictions": [], "missing_information": []}}


@pytest.fixture(autouse=True)
def _aiad_on(monkeypatch):
    monkeypatch.setenv("AI_CLIENT_TOKEN", "SIMULATED-test-token")
    monkeypatch.delenv("AI_CLIENT_TOKEN_FILE", raising=False)
    av._recent.clear()
    yield
    av.shutdown()


def _idea(n: int):
    idea = make_idea(f"sim-{n}", f"AIADSIM26NOV{100 + n}CE", 9700 + n, "10:00")
    idea.symbol = f"AIADSIM{n}"                              # its own underlying: one live idea per contract (T-1352)
    idea.contract = {**idea.contract, "underlying": idea.symbol, "strike": 100.0 + n}
    idea.emit("ACTIVATED", at("10:05"), 10.2, targets=[11.0, 12.0, 13.0], stop=8.0)
    return idea


def _deterministic(store, idea_id: str) -> dict:
    full = store.idea(idea_id)
    idea = {k: full.get(k) for k in ("status", "entry", "stop", "targets", "family")}
    idea["events"] = [e["type"] for e in full.get("events") or []]
    rows = store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY", "HELD_BACKTEST"], limit=50)
    inbox = sorted((r["payload"]["event_type"], r["status"], r["category"],
                    r["title"].replace(idea_id, "<id>"), r["message"]) for r in rows
                   if r["payload"].get("idea_id") == idea_id)
    return {"idea": idea, "inbox": inbox}


def _validation_rows(store, idea_id: str) -> list[dict]:
    return [r for r in av.list_validations(store, limit=50) if r["decision_id"].startswith(f"idea:{idea_id}:")]


def _wait_worker():
    av._executor.submit(lambda: None).result(timeout=30)


def _down(*_a, **_k):
    raise httpx.ConnectError("SIMULATED: connection refused")


def _timeout(*_a, **_k):
    raise httpx.ReadTimeout("SIMULATED: AI service too slow")


@pytest.mark.parametrize("mode,call,expected", [
    ("healthy", lambda *a, **k: HEALTHY, ("SUPPORTED", None)),
    ("down", _down, ("UNAVAILABLE", "AIAD_UNAVAILABLE")),
    ("timeout", _timeout, ("ERROR", "TIMEOUT")),
    ("malformed", lambda *a, **k: ["not", "an", "answer"], ("ERROR", "AIAD_ERROR")),
])
def test_same_inputs_same_deterministic_result_only_the_advisory_row_differs(tmp_path, monkeypatch, mode, call, expected):
    baseline_store = IdeaStore(tmp_path / "baseline.sqlite3", "LIVE")
    baseline_store.initialize()
    monkeypatch.delenv("AI_CLIENT_TOKEN", raising=False)
    monkeypatch.delenv("AI_CLIENT_TOKEN_FILE", raising=False)
    monkeypatch.delenv("AIAD_CLIENT_TOKEN", raising=False)     # ai not used at all (no token): the reference result
    monkeypatch.delenv("AIAD_CLIENT_TOKEN_FILE", raising=False)
    _pass(baseline_store, _idea(1))
    baseline = _deterministic(baseline_store, "sim-1")
    assert baseline["inbox"], "the pass must create an inbox row for the comparison to mean anything"
    monkeypatch.setenv("AI_CLIENT_TOKEN", "SIMULATED-test-token")

    store = IdeaStore(tmp_path / f"{mode}.sqlite3", "LIVE")
    store.initialize()
    seen_inbox_rows: list[int] = []

    def recording(*args, **kwargs):                          # count what the owner already sees when ai is asked
        seen_inbox_rows.append(len(store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY"], limit=50)))
        return call(*args, **kwargs)
    monkeypatch.setattr(av, "_call", recording)
    _pass(store, _idea(1))
    _wait_worker()
    assert _deterministic(store, "sim-1") == baseline
    rows = _validation_rows(store, "sim-1")
    assert [(r["status"], r["error_code"]) for r in rows] == [expected]
    assert seen_inbox_rows and all(n >= 1 for n in seen_inbox_rows)   # no inference before the gate


def test_a_hung_aiad_never_delays_the_pass_and_recovery_is_its_own_labelled_row(tmp_path, monkeypatch):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    release, busy = threading.Event(), threading.Event()

    def hung(*_a, **_k):
        busy.set()
        release.wait(30)
        raise httpx.ConnectError("SIMULATED: still down")
    monkeypatch.setattr(av, "_call", hung)
    started = time.monotonic()
    _pass(store, _idea(2))
    assert time.monotonic() - started < 5 and busy.wait(10)  # the pass finished while ai hangs
    assert _deterministic(store, "sim-2")["inbox"]
    release.set()
    _wait_worker()
    assert [r["status"] for r in _validation_rows(store, "sim-2")] == ["UNAVAILABLE"]

    monkeypatch.setattr(av, "_call", lambda *a, **k: HEALTHY)  # ai is back
    _pass(store, _idea(3))
    _wait_worker()
    assert [r["status"] for r in _validation_rows(store, "sim-3")] == ["SUPPORTED"]
    assert [r["status"] for r in _validation_rows(store, "sim-2")] == ["UNAVAILABLE"]   # the outage stays labelled
