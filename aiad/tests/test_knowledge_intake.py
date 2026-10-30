"""Evidence intake (moved from MIA's knowledge_bridge): projection, idempotency, reviews, failures."""
import json

import httpx
import pytest

from aiad.intelligence.connectors.mia import MiaConnector
from aiad.knowledge import intake, store

DECISION = {"decision_id": "d1", "created_at": "2026-10-05T04:00:00+00:00", "instrument": "NIFTY", "mode": "SHADOW",
            "decision": "WATCH_CE", "reasons": ["Provider conflict"], "debug_blob": "MUST_NOT_INDEX"}
IDEA = {"idea_id": "i1", "events": [{"type": "OPENED", "at": "2026-10-05T04:00:00+00:00"},
                                    {"type": "TARGET_HIT", "at": "2026-10-05T05:00:00+00:00"}]}


@pytest.fixture
def mia(monkeypatch, tmp_path):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "k.sqlite3"))
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        path = request.url.path
        if path == "/api/orchestrator/history":
            return httpx.Response(200, json={"items": [DECISION, {**DECISION, "decision_id": "sim", "mode": "SIMULATED"},
                                                       {**DECISION, "decision_id": "rep", "mode": "REPLAY"},
                                                       {**DECISION, "decision_id": "tst", "mode": "test"},
                                                       {**DECISION, "decision_id": "leak", "access_token": "x" * 24}]})
        if path == "/api/orchestrator/batch/daily":
            return httpx.Response(200, json={"items": [{"date": "2026-10-05", "mode": "SHADOW", "total_decisions": 3}]})
        if path == "/api/orchestrator/ideas":
            return httpx.Response(200, json={"items": [IDEA]})
        if path == "/api/orchestrator/ideas/i1/review":
            return httpx.Response(200, json={"idea_id": "i1", "instrument": "NIFTY", "outcome": "TARGET", "result_pct": 1.2})
        return httpx.Response(404)
    return MiaConnector("http://127.0.0.1:8001", transport=httpx.MockTransport(handler)), calls


def test_intake_indexes_closed_idea_reviews_once_and_never_the_retired_engines_records(mia):
    """T-2493 (T-2144): the retired NIFTY engine's decisions and daily reports are not pulled any more; the reviews of
    closed live ideas are, projected to their fields and checkpointed."""
    connector, calls = mia
    first = intake.run_once(connector)
    assert first["status"] == "OK" and first["observed"] == 1 and first["indexed"] == 1
    second = intake.run_once(connector)
    assert second["indexed"] == 0 and calls.count("/api/orchestrator/ideas/i1/review") == 1  # checkpointed
    assert "/api/orchestrator/history" not in calls and "/api/orchestrator/batch/daily" not in calls
    docs = store.list_documents(limit=20)
    assert {d["sourceType"] for d in docs["items"]} == {"orchestrator_review"}
    assert "MUST_NOT_INDEX" not in json.dumps(docs)
    assert intake.recent_runs()[0]["status"] == "OK"


def test_a_replay_or_test_review_is_not_indexed(mia, monkeypatch):
    connector, _ = mia
    monkeypatch.setattr(connector, "idea_review", lambda key: {"idea_id": key, "instrument": "NIFTY", "mode": "REPLAY"})
    out = intake.run_once(connector)
    assert out["observed"] == 1 and out["indexed"] == 0 and store.list_documents(limit=5)["count"] == 0


def test_mia_down_is_recorded_as_degraded_not_a_crash(monkeypatch, tmp_path):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "k.sqlite3"))
    down = MiaConnector("http://127.0.0.1:8001", transport=httpx.MockTransport(
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("refused"))))
    out = intake.run_once(down)
    assert out["status"] == "DEGRADED" and len(out["errors"]) == 1 and out["indexed"] == 0


def test_connector_passes_a_validated_session_filter():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"items": []})
    connector = MiaConnector("http://127.0.0.1:8001", transport=httpx.MockTransport(handler))
    connector.ideas("live", 50, session="2026-10-05")
    assert seen[-1]["session"] == "2026-10-05"
    from aiad.intelligence.connectors.mia import ConnectorError
    with pytest.raises(ConnectorError):
        connector.ideas("live", session="5 Oct")
