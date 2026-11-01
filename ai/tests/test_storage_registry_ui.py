"""T-159 storage/retention from the UI, T-117 request history + admission + registry view, T-128 client
metadata and the explicit market assessment. All rows are SIMULATED."""
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.intelligence import assessment, request_log
from aiad.models.registry import ModelDefinition
from aiad.security.clients import (
    capability_allowed,
    create_client,
    list_clients,
    update_metadata,
)
from aiad.storage import disk, runtime_settings
from aiad.storage.db import connect, migrate
from tests.test_phase2 import snap

UI = {"X-AIAD-Token": "tok"}
GIB = 1024**3


def _old_row(conn, days_old, capability="text/generate", client="mia"):
    created = (datetime.now(UTC) - timedelta(days=days_old)).isoformat()
    conn.execute("INSERT INTO intelligence_requests (created_at, client, request_id, capability, priority, status, "
                 "context_json, result_json, model) VALUES (?,?,?,?,?,?,?,?,?)",
                 (created, client, f"r{days_old}", capability, "normal", "ok", '{"prompt": "SIMULATED evidence"}',
                  json.dumps({"status": "ok", "result": {"text": "SIMULATED answer"}}), "qwen3:8b"))
    conn.commit()


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    monkeypatch.setenv("AIAD_REQUEST_DETAIL_DAYS", "30")
    monkeypatch.delenv("AIAD_ARCHIVE_DIR", raising=False)
    db = tmp_path / "aiad.sqlite3"
    conn = connect(db)
    migrate(conn)
    token = create_client(conn, "mia", tags=["market"], description="SIMULATED host")
    for days in (1, 10, 20, 40):
        _old_row(conn, days)
    conn.close()
    model = ModelDefinition(id="qwen3:8b", digest="d8", size_bytes=int(5.2 * GIB), local_verified=True,
                            declared_capabilities=["text", "coding", "reasoning", "structured-output"])
    monkeypatch.setattr(api_app, "snapshot", lambda: snap(6, vram_free_gb=4.2, ram_gb=16, ram_free_gb=6))
    monkeypatch.setattr(api_app, "discover", lambda *a, **k: object())
    monkeypatch.setattr(api_app, "build_registry", lambda d: [model])
    client = TestClient(create_app("tok", db_path=db), base_url="http://127.0.0.1:8766")
    return client, {"Authorization": f"Bearer {token}"}, db


# ---- T-159 ----

def test_runtime_setting_overrides_env_and_resets(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_REQUEST_DETAIL_DAYS", "7")
    conn = connect(tmp_path / "a.sqlite3")
    migrate(conn)
    assert runtime_settings.request_detail_days(conn)["value"] == 7
    assert runtime_settings.request_detail_days(conn)["source"] == "env"
    s = runtime_settings.set_request_detail_days(conn, 14)
    assert s["value"] == 14 and s["source"] == "ui" and s["previous"] == {"value": 7, "source": "env"}
    assert request_log.detail_days(conn) == 14            # readers see it at once: no reinstall/restart
    with pytest.raises(ValueError):
        runtime_settings.set_request_detail_days(conn, 0)
    assert runtime_settings.set_request_detail_days(conn, None)["value"] == 7


def test_storage_view_lists_stores_free_space_and_mia_managed(setup):
    client, _, _ = setup
    body = client.get("/v1/data/storage", headers=UI).json()
    ids = {s["id"] for s in body["stores"]}
    assert {"aiad-db", "knowledge", "repo-index", "models"} <= ids
    aiad_db = next(s for s in body["stores"] if s["id"] == "aiad-db")
    assert aiad_db["bytes"] > 0 and aiad_db["details"]["rows"] == 4
    assert body["filesystems"] and body["filesystems"][0]["free"] > 0
    assert body["retention"]["value"] == 30 and body["mia"]["evidence_retention"] == "managed by the ideas service"
    assert client.get("/v1/data/storage").status_code == 401


def test_low_disk_space_warns(setup, monkeypatch):
    client, _, _ = setup
    monkeypatch.setenv("AIAD_DISK_WARN_FREE_PERCENT", "100")   # every disk is "too full" now
    body = client.get("/v1/data/storage", headers=UI).json()
    assert body["warnings"] and "Low disk space" in body["warnings"][0]
    assert all(fs["warn"] for fs in body["filesystems"] if fs.get("available"))


def test_retention_change_previews_then_applies_without_deleting(setup):
    client, _, db = setup
    preview = client.post("/v1/settings/retention", json={"request_detail_days": 15}, headers=UI).json()
    assert preview["applied"] is False and preview["preview"]["rows"] == 2      # the 20- and 40-day rows
    conn = connect(db)
    assert conn.execute("SELECT COUNT(*) FROM intelligence_requests WHERE context_json != ?",
                        (request_log.COMPACTED,)).fetchone()[0] == 4            # a preview changes nothing
    conn.close()
    done = client.post("/v1/settings/retention", json={"request_detail_days": 15, "confirm": True}, headers=UI).json()
    assert done["applied"] is True and done["current"]["value"] == 15 and done["current"]["source"] == "ui"
    conn = connect(db)
    rows = conn.execute("SELECT request_id, context_json FROM intelligence_requests ORDER BY request_id").fetchall()
    conn.close()
    assert len(rows) == 4                                                       # nothing deleted
    assert {r[0] for r in rows if r[1] == request_log.COMPACTED} == {"r20", "r40"}
    reset = client.post("/v1/settings/retention", json={"request_detail_days": None, "confirm": True}, headers=UI).json()
    assert reset["current"]["source"] == "env" and reset["current"]["value"] == 30
    assert client.post("/v1/settings/retention", json={"request_detail_days": 9999}, headers=UI).status_code == 422


def test_disk_report_handles_missing_stores(tmp_path):
    conn = connect(tmp_path / "aiad.sqlite3")
    migrate(conn)
    out = disk.report(tmp_path, conn, knowledge_db=tmp_path / "none.sqlite3", archive_dir=tmp_path / "nope")
    k = next(s for s in out["stores"] if s["id"] == "knowledge")
    assert k["bytes"] is None and k["details"] == {}


# ---- T-117 ----

def test_knowledge_calls_and_filters_appear_in_requests(setup):
    client, auth, _ = setup
    doc = {"source_type": "market_news", "source_key": "n1", "title": "SIMULATED Reliance breakout",
           "body": "Reliance breakout on strong volume.", "symbol": "RELIANCE"}
    assert client.post("/v1/knowledge/documents", json={"documents": [doc]}, headers=auth).json()["accepted"] == 1
    client.get("/v1/knowledge/search", params={"q": "breakout"}, headers=auth)
    body = client.get("/v1/data/requests", params={"kind": "knowledge"}, headers=UI).json()
    caps = [r["capability"] for r in body["items"]]
    assert caps == ["knowledge/search", "knowledge/publish"]
    assert body["facets"]["kinds"]["knowledge"] == 2 and body["facets"]["kinds"]["text"] == 4
    assert body["retention"]["value"] == 30
    detail = client.get(f"/v1/data/requests/{body['items'][1]['id']}", headers=UI).json()
    assert detail["context"]["source_keys"] == ["n1"] and "body" not in json.dumps(detail["context"])
    assert client.get("/v1/data/requests", params={"kind": "bogus"}, headers=UI).status_code == 422
    texts = client.get("/v1/data/requests", params={"kind": "text", "client": "mia"}, headers=UI).json()["items"]
    assert len(texts) == 4 and any(r["compacted"] for r in texts)               # the 40-day row


def test_admission_explains_why_a_model_is_refused(setup):
    client, _, _ = setup
    body = client.get("/v1/admission", headers=UI).json()
    m = body["models"][0]
    assert m["id"] == "qwen3:8b" and [p["num_ctx"] for p in m["plans"]] == [4096, 8192, 16384]
    big = m["plans"][-1]
    assert big["outcome"] == "reject" and "needs ~" in big["reasons"][0]
    assert set(body["decisions"]) == {"market/explain_decision", "text/generate"}
    assert body["gpus"][0]["vram_free"] is not None


def test_registry_view_never_shows_tokens(setup):
    client, auth, _ = setup
    body = client.get("/v1/clients", headers=UI).json()
    mia = body["clients"][0]
    assert mia["name"] == "mia" and mia["tags"] == ["market"] and mia["capabilities"] is None
    assert "aiad_" not in json.dumps(body) and "token_hash" not in json.dumps(body)
    assert "knowledge/search" in body["capabilities"]
    assert client.get("/v1/clients", headers={"Authorization": auth["Authorization"]}).status_code == 401


# ---- T-128 ----

def test_capability_allow_list_is_enforced_and_default_allows_all(setup):
    client, auth, db = setup
    conn = connect(db)
    assert update_metadata(conn, "mia", capabilities=["knowledge/*"])
    conn.close()
    r = client.post("/v1/intelligence/jobs", json={"domain": "text", "task": "generate", "context": {}}, headers=auth)
    assert r.status_code == 403 and "not granted" in r.json()["detail"]
    assert client.get("/v1/knowledge/search", params={"q": "x"}, headers=auth).status_code == 200
    conn = connect(db)
    update_metadata(conn, "mia", all_capabilities=True)
    assert list_clients(conn)[0]["capabilities"] is None
    conn.close()


def test_metadata_validation(tmp_path):
    conn = connect(tmp_path / "a.sqlite3")
    migrate(conn)
    with pytest.raises(ValueError):
        create_client(conn, "x", tags=["Bad Tag!"])
    with pytest.raises(ValueError):
        create_client(conn, "y", capabilities=[])
    with pytest.raises(ValueError):
        create_client(conn, "z", capabilities=["no-slash"])
    create_client(conn, "ok", capabilities=["market/*", "text/generate"], tags=["RTX2060"])
    row = list_clients(conn)[0]
    assert row["capabilities"] == ["market/*", "text/generate"] and row["tags"] == ["rtx2060"]
    assert capability_allowed(row["capabilities"], "market/answer_question")
    assert not capability_allowed(row["capabilities"], "knowledge/purge")
    assert capability_allowed(None, "anything/at_all")


@pytest.mark.parametrize("result,context,label,code", [
    ({"status": "rejected", "warnings": ["bad"]}, {}, "ERROR", "CONTEXT_ERROR"),
    ({"status": "unavailable", "model_path": []}, {}, "UNAVAILABLE", "MODEL_UNAVAILABLE"),
    ({"status": "unavailable", "model_path": [{"model_id": "m", "outcome": "error", "failure_type": "TIMEOUT"}]},
     {}, "UNAVAILABLE", "TIMEOUT"),
    ({"status": "unavailable", "model_path": [{"model_id": "m", "outcome": "fail", "failure_type": "VALIDATION_FAILURE"}]},
     {}, "UNAVAILABLE", "INVALID_RESPONSE"),
    ({"status": "ok", "result": {"contradictions": ["x"]}, "data_quality": {"level": "LIVE_FRESH"}}, {}, "CONTRADICTED", None),
    ({"status": "ok", "result": {"summary": "s"}, "data_quality": {"level": "LIVE_FRESH"}}, {}, "SUPPORTED", None),
    ({"status": "ok", "result": {"summary": "s", "missing_information": ["iv"]}, "data_quality": {"level": "LIVE_FRESH"}},
     {}, "INCONCLUSIVE", None),
    ({"status": "ok", "result": {"summary": "s"}, "data_quality": {"level": "DEGRADED",
      "reasons": ["only 1 independent live sources"]}}, {}, "INCONCLUSIVE", None),
    ({"status": "ok", "result": {"summary": "s"}, "data_quality": {"level": "DEGRADED",
      "reasons": ["only 1 independent live sources"]}}, {"mode": "LIVE_IDEA"}, "SUPPORTED", None),
    ({"status": "ok", "result": {"summary": "s"}, "data_quality": {"level": "STALE", "reasons": ["old"]}},
     {"mode": "LIVE_IDEA"}, "INCONCLUSIVE", None),
])
def test_assessment_matches_mias_rule(result, context, label, code):
    out = assessment.assess(result, context)
    assert out["label"] == label and out["code"] == code and out["rule"].startswith("aiad-market-v1")


# ---- T-118 ----

def test_retriever_comparison_runs_offline_on_the_heldout_set(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    from aiad.knowledge.evaluation import compare_retrievers

    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "keep.sqlite3"))
    dataset = Path(__file__).resolve().parents[1] / "docs" / "evaluation" / "knowledge_heldout_v1.json"
    report = compare_retrievers(dataset)                      # no embedding model: offline arms only
    assert report["answerable"] == 28 and report["negatives"] == 8
    assert set(report["arms"]) == {"bm25", "hashed_vector", "production_hybrid"}
    assert report["arms"]["bm25"]["k3"]["mean_recall_at_k"] >= 0.9
    assert report["review"]["status"] == "DRAFT_NEEDS_USER_REVIEW"
    assert os.environ["AIAD_KNOWLEDGE_DB"] == str(tmp_path / "keep.sqlite3")   # the real store path is restored


def test_compressor_keeps_verbatim_sentences_within_budget():
    from aiad.knowledge.compressor import compress

    passages = [{"key": "a", "text": "Ports are listed here. The tracker uses port 8002. Unrelated filler sentence."},
                {"key": "b", "text": "Something else entirely. More filler about nothing."}]
    out = compress("Which port does the tracker use?", passages, budget_chars=60)
    assert out["chars_out"] <= 60 and "The tracker uses port 8002." in [s["text"] for s in out["sentences"]]
    assert all(s["text"] in passages[0]["text"] + passages[1]["text"] for s in out["sentences"])
