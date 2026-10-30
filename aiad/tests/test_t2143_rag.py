"""T-2143 (owner 29 Oct: "RAG is not visible and not used to give better analysis"). Root cause: no answer task read
the knowledge library; there was no index refresh and nothing on screen said what the index held or when it was last
refreshed. Fails on the old code: no library section, no `sources` on a desk answer, no refresh_index / index_state,
no /v1/knowledge/refresh, no refresh job and no `retrieval` block in the operations summary. SIMULATED data only."""
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.intelligence import library, trade_desk
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.knowledge import store
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate
from tests.test_trade_desk import BLOCKED, DAY, IDEA

NOW = datetime(2026, 10, 29, 4, 0, tzinfo=UTC)


def _news(key, title, symbol, published, body="SIMULATED story body"):
    return store.ingest_document(source_type="news", source_key=key, title=title, body=body, symbol=symbol,
                                 source_name="SIMULATED wire", published_at=published, url=f"https://example.test/{key}")


@pytest.fixture
def kstore(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "k.sqlite3"))
    _news("a", "SIMULATED Ltd wins order", "SIMULATED", "2026-10-28T09:00:00+00:00", "Order worth 120 crore for SIMULATED")
    _news("b", "SIMULATED Ltd board meets", "SIMULATED", "2026-10-27T09:00:00+00:00")
    _news("future", "SIMULATED Ltd dated tomorrow", "SIMULATED", "2026-10-30T09:00:00+00:00")
    store.ingest_document(source_type="orchestrator_decision", source_key="d1", title="orchestrator decision · x",
                          body="SIMULATED decision record", symbol="SIMULATED", published_at="2026-10-28T08:00:00+00:00")
    return tmp_path / "k.sqlite3"


# ---- retrieval for desk answers ----

def test_the_library_sends_news_about_the_rows_symbol_never_mias_own_records_or_future_stories(kstore):
    ev = trade_desk.gather([BLOCKED], [IDEA], {"idea": IDEA}, DAY)
    rows, sources, facts = library.retrieve(ev, store.search_knowledge, NOW)
    titles = [s["title"] for s in sources]
    assert facts == {"used": True, "count": 2, "symbol": "SIMULATED"}
    assert titles == ["SIMULATED Ltd wins order", "SIMULATED Ltd board meets"]   # no decision record, no future story
    assert sources[0]["published_at"].startswith("2026-10-28") and sources[0]["source_type"] == "news"
    assert all(len(r["excerpt"]) <= library.EXCERPT_CHARS for r in rows)


def test_no_symbol_or_a_failing_store_is_said_not_hidden():
    assert library.retrieve({"note": "today"}, store.search_knowledge, NOW)[2] == {
        "used": False, "count": 0, "reason": "the question names no stock or index"}

    def broken(*a, **k):
        raise OSError("disk")
    facts = library.retrieve({"idea": {"symbol": "ABC"}}, broken, NOW)[2]
    assert facts["used"] is False and facts["reason"] == "library search failed (OSError)"


def test_a_desk_answer_names_the_library_documents_it_was_sent(kstore, tmp_path):
    from tests.test_agent import capture_handler
    from tests.test_phase2 import ollama, snap

    conn = connect(tmp_path / "r.sqlite3")
    migrate(conn)
    bodies: list = []
    ev = trade_desk.gather([BLOCKED], [IDEA], {"idea": IDEA}, DAY)
    r = run_intelligence(
        IntelligenceRequest(domain="market", task="answer_question", context={"question": "Why this idea?", "evidence": ev}),
        conn, transport=ollama(capture_handler(["The story 'SIMULATED Ltd wins order' (28 Oct) reports an order of 120 crore."],
                                               bodies)), snap=snap(12), providers=["local"], now=NOW)
    assert r.status == "ok", r.warnings
    assert [s["title"] for s in r.sources] == ["SIMULATED Ltd wins order", "SIMULATED Ltd board meets"]
    assert r.retrieval["used"] is True
    prompt = json.dumps(bodies[0])
    assert "SIMULATED Ltd wins order" in prompt and "background only" in prompt
    # 120 is in a library excerpt that was sent, so the grounding check accepts it
    assert next(c for c in r.validation.checks if c.name == "grounded_in_evidence").passed


# ---- index refresh and state ----

def test_refresh_repairs_the_search_index_and_records_the_run(kstore):
    with store._connect_db() as conn:   # a chunk missing from the FTS index (e.g. after a locked write)
        conn.execute("DELETE FROM rag_chunks_fts WHERE rowid = (SELECT MIN(chunk_id) FROM rag_chunks)")
        conn.commit()
    assert store.index_state(NOW)["last_refresh_status"] == "NO_RUNS"
    out = store.refresh_index(NOW)
    assert out["status"] == "OK" and out["fts_added"] == 1 and out["device"] == "cpu"
    assert out["documents"] == 4
    state = store.index_state(NOW)
    assert state["last_refresh_at"] == NOW.isoformat() and state["last_refresh_status"] == "OK"
    assert state["newest_document_at"] == "2026-10-28T09:00:00+00:00"   # the story dated tomorrow is not "newest"
    assert store.index_runs(5)[0]["fts_added"] == 1
    assert store.refresh_index(NOW + timedelta(days=1))["fts_added"] == 0   # nothing left to repair


@pytest.fixture
def svc(kstore, tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    monkeypatch.setattr(api_app, "snapshot", lambda: object())
    monkeypatch.setattr(api_app, "should_probe_gguf", lambda snap: False)
    monkeypatch.setattr(api_app, "max_model_weight_for_gguf_probe", lambda snap: None)
    monkeypatch.setattr(api_app, "discover", lambda **kw: [])
    monkeypatch.setattr(api_app, "build_registry", lambda found: [])
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    return client, {"Authorization": f"Bearer {token}"}, db


def test_the_refresh_route_and_the_jobs_and_summary_show_it(svc, monkeypatch):
    client, auth, db = svc
    real_index_state = store.index_state   # the summary judges "newest" as of the fixed NOW, not the wall clock
    monkeypatch.setattr(store, "index_state", lambda now=None: real_index_state(now=NOW))
    assert client.post("/v1/knowledge/refresh").status_code == 401
    out = client.post("/v1/knowledge/refresh", headers=auth).json()
    assert out["status"] == "OK"
    job = next(j for j in client.get("/v1/operations/jobs", headers=auth).json()["jobs"] if j["id"] == "aiad-knowledge-refresh")
    assert job["status"] == "OK" and job["last_run_at"] == out["at"] and job["result"]["documents"] == 4
    know = client.get("/v1/operations/summary", headers=auth).json()["knowledge"]
    assert know["index"]["engine"].startswith("FTS5 BM25") and know["index"]["newest_document_at"].startswith("2026-10-28")


def test_the_summary_counts_answers_that_used_the_library_and_lists_their_sources(svc):
    client, auth, db = svc
    conn = connect(db)
    now = datetime.now(UTC)
    rows = [(now - timedelta(hours=1), "ok", {"sources": [{"title": "SIMULATED Ltd wins order", "published_at": "2026-10-28",
                                                          "source_type": "news", "url": "https://example.test/a"}]}),
            (now - timedelta(hours=2), "ok", {"sources": []}),
            (now - timedelta(hours=3), "unavailable", {"sources": []})]
    for at, status, result in rows:
        conn.execute("INSERT INTO intelligence_requests (created_at, client, request_id, capability, priority, status,"
                     " seconds, context_json, result_json) VALUES (?,?,?,?,?,?,?,?,?)",
                     (at.isoformat(), "mia", "r", "market/answer_question", "normal", status, 1.0, "{}", json.dumps(result)))
    conn.commit()
    conn.close()
    ret = client.get("/v1/operations/summary", headers=auth).json()["retrieval"]
    assert ret["answers"] == 2 and ret["with_sources"] == 1
    assert ret["latest"][0]["sources"] == [{"title": "SIMULATED Ltd wins order", "published_at": "2026-10-28",
                                            "source_type": "news"}]   # no url, no answer text


ROUTE_NOW = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)   # T-2493: the route's clock is pinned (the age limit needs it)


def test_t2478_client_search_news_only_applies_the_library_rule(kstore, tmp_path, monkeypatch):
    """Ask MarketMind's facts card asks news_only: no decision records, no future-dated story."""
    from aiad.api import knowledge_routes
    monkeypatch.setattr(knowledge_routes, "_now", lambda: ROUTE_NOW)
    store.ingest_document(source_type="news", source_key="future2", title="SIMULATED future story", body="x",
                          symbol="SIMULATED", published_at=(datetime.now(UTC) + timedelta(days=2)).isoformat())
    db = tmp_path / "aiad.sqlite3"
    conn = connect(db)
    migrate(conn)
    auth = {"Authorization": f"Bearer {create_client(conn, 'mia')}"}
    conn.close()
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    params = {"q": "SIMULATED", "symbol": "SIMULATED", "limit": 5}
    raw = client.get("/v1/knowledge/search", params=params, headers=auth).json()["results"]
    # T-2493: the retired NIFTY engine's decision records are out of every plain search; an audit names the type
    assert "orchestrator_decision" not in {r["sourceType"] for r in raw}
    audit = client.get("/v1/knowledge/search", params={**params, "source_type": "orchestrator_decision"}, headers=auth)
    assert [r["sourceType"] for r in audit.json()["results"]] == ["orchestrator_decision"]
    kept = client.get("/v1/knowledge/search", params={**params, "news_only": "true"}, headers=auth).json()
    titles = {r["title"] for r in kept["results"]}   # at the route's 30 Oct 12:00 the fixture's 30 Oct story is past
    assert titles == {"SIMULATED Ltd wins order", "SIMULATED Ltd board meets", "SIMULATED Ltd dated tomorrow"}
    assert kept["count"] == 3 and "SIMULATED future story" not in titles



def test_t2485_news_only_finds_index_stories_by_alias_tag_and_by_text_not_records_or_future(kstore, tmp_path, monkeypatch):
    """Live 30 Oct: ask/evidence?symbol=NIFTY found nothing although the library had NIFTY stories: the collector tags
    them NIFTY50 (or leaves the name in the text only) and the search filtered on the literal tag NIFTY."""
    from aiad.api import knowledge_routes
    monkeypatch.setattr(knowledge_routes, "_now", lambda: ROUTE_NOW)
    _news("n1", "Nifty 50 ends higher on banks", "NIFTY50", "2026-10-29T09:00:00+00:00", "Nifty 50 closed higher")
    _news("n2", "Markets wrap: Nifty steadies", "MARKET", "2026-10-27T09:00:00+00:00", "The Nifty steadied near 25000")
    _news("n3", "Nifty dated tomorrow", "NIFTY50", (datetime.now(UTC) + timedelta(days=2)).isoformat(), "Nifty future")
    store.ingest_document(source_type="orchestrator_decision", source_key="nd", title="orchestrator decision NIFTY",
                          body="Nifty decision record", symbol="NIFTY", published_at="2026-10-28T08:00:00+00:00")
    db = tmp_path / "aiad.sqlite3"
    conn = connect(db)
    migrate(conn)
    auth = {"Authorization": f"Bearer {create_client(conn, 'mia')}"}
    conn.close()
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    out = client.get("/v1/knowledge/search", params={"q": "NIFTY", "symbol": "NIFTY", "limit": 5, "news_only": "true"},
                     headers=auth).json()
    titles = {r["title"] for r in out["results"]}
    assert titles == {"Nifty 50 ends higher on banks", "Markets wrap: Nifty steadies"}
    assert out["count"] == 2
