"""Knowledge store (moved from MIA, T-104): revisions, point-in-time search, evaluation, client API."""
import sqlite3
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.knowledge import store as rag
from aiad.knowledge.evaluation import evaluate_rankings
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate


@pytest.fixture
def corpus(monkeypatch, tmp_path):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    rag.ensure_rag_schema()
    return monkeypatch


def add(monkeypatch, key, indexed, published, source_type="evaluation"):
    monkeypatch.setattr(rag, "_now_iso", lambda: indexed)
    return rag.ingest_document(source_type=source_type, source_key=key, title="NIFTY volatility evidence",
                               body="Oil volatility affects market context.", published_at=published,
                               source_name="SIMULATED test evidence")


# T-3269: FTS5 is required; the date-ordered path is only the stopwords-only query ("the latest") now
@pytest.mark.parametrize("query", ["volatility", "the latest"])
def test_temporal_filter_excludes_future_publication_and_revision(corpus, query):
    add(corpus, "known", "2026-10-01T08:00:00+00:00", "2026-10-01T07:00:00+00:00")
    add(corpus, "future-news", "2026-10-01T08:00:00+00:00", "2026-10-02T07:00:00+00:00")
    add(corpus, "late-ingest", "2026-10-02T08:00:00+00:00", "2026-10-01T07:00:00+00:00")
    result = rag.search_knowledge(query, source_type="evaluation", as_of="2026-10-01T10:00:00+00:00")
    assert [item["documentId"] for item in result["results"]] == ["evaluation:known"]
    assert result["results"][0]["citations"][0]["contentHash"]


def test_cache_isolation_naive_cutoff_and_freshness_clock(corpus):
    add(corpus, "known", "2026-10-01T08:00:00+00:00", "2026-10-01T07:00:00+00:00")
    assert rag.search_knowledge("volatility", source_type="evaluation", as_of="2026-09-30T10:00:00Z")["count"] == 0
    assert rag.search_knowledge("volatility", source_type="evaluation")["count"] == 1
    add(corpus, "new", "2026-10-01T09:00:00+00:00", "2026-10-01T08:00:00+00:00")
    assert rag.search_knowledge("volatility", source_type="evaluation")["count"] == 2
    with pytest.raises(ValueError, match="timezone"):
        rag.search_knowledge("volatility", as_of="2026-10-01T10:00:00")
    assert rag._freshness_score("2026-10-01T08:00:00Z", datetime(2026, 10, 1, 8, tzinfo=UTC)) == 1


def test_old_revision_stays_searchable_and_revisions_are_immutable(corpus):
    add(corpus, "revision", "2026-10-01T08:00:00+00:00", "2026-10-01T07:00:00+00:00")
    corpus.setattr(rag, "_now_iso", lambda: "2026-10-02T08:00:00+00:00")
    rag.ingest_document(source_type="evaluation", source_key="revision", title="Changed earnings evidence",
                        body="New profit results supersede the earlier volatility context.",
                        published_at="2026-10-02T07:00:00Z")
    assert rag.search_knowledge("volatility", source_type="evaluation",
                                as_of="2026-10-01T10:00:00Z")["results"][0]["title"] == "NIFTY volatility evidence"
    assert rag.search_knowledge("earnings", source_type="evaluation")["results"][0]["title"] == "Changed earnings evidence"
    with rag._connect_db() as connection, pytest.raises(sqlite3.IntegrityError, match="immutable"):
        connection.execute("DELETE FROM rag_revisions")


def test_purge_removes_current_documents_of_one_type_only(corpus):
    add(corpus, "a", "2026-10-01T08:00:00+00:00", "2026-10-01T07:00:00+00:00", source_type="ticker_snapshot")
    add(corpus, "b", "2026-10-01T08:00:00+00:00", "2026-10-01T07:00:00+00:00")
    assert rag.purge_source_type("ticker_snapshot")["documents"] == 1
    assert rag.search_knowledge("volatility", source_type="ticker_snapshot")["count"] == 0
    assert rag.search_knowledge("volatility", source_type="evaluation")["count"] == 1


def test_ranking_metrics_deduplicate_and_handle_unanswerable():
    cases = [{"id": "a", "category": "company", "expected_document_ids": ["one", "two"]},
             {"id": "b", "category": "unknown", "expected_document_ids": []}]
    result = evaluate_rankings(cases, {"a": ["wrong", "one", "one"], "b": ["wrong"]}, {"a": 2, "b": 10}, k=3)
    assert result["mean_recall_at_k"] == .5 and result["mean_reciprocal_rank"] == .5
    assert result["unanswerable_false_result_rate"] == 1 and result["p95_ms"] == 10


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    db = tmp_path / "aiad.sqlite3"
    conn = connect(db)
    migrate(conn)
    token = create_client(conn, "mia")
    conn.close()
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    return client, {"Authorization": f"Bearer {token}"}


def test_client_publishes_searches_and_purges(api):
    client, auth = api
    doc = {"source_type": "research_note", "source_key": "n1", "title": "SIMULATED Reliance breakout",
           "body": "Reliance breakout on strong volume.", "symbol": "RELIANCE", "published_at": "2026-10-01T07:00:00Z"}
    r = client.post("/v1/knowledge/documents", json={"documents": [doc]}, headers=auth)
    assert r.status_code == 200 and r.json()["accepted"] == 1
    found = client.get("/v1/knowledge/search", params={"q": "breakout volume", "symbol": "RELIANCE"}, headers=auth).json()
    assert found["count"] == 1 and found["results"][0]["citations"]
    assert client.get("/v1/knowledge/metrics", headers=auth).json()["documents"]["count"] == 1
    assert client.post("/v1/knowledge/purge", json={"source_type": "research_note"}, headers=auth).json()["documents"] == 1


def test_knowledge_api_rejects_missing_tokens_browsers_secrets_and_bad_input(api):
    client, auth = api
    doc = {"source_type": "x", "source_key": "k", "body": "b"}
    assert client.get("/v1/knowledge/metrics").status_code == 401
    assert client.get("/v1/knowledge/metrics", headers={**auth, "Origin": "http://evil.example"}).status_code == 403
    assert client.post("/v1/knowledge/documents", json={"documents": [{**doc, "source_type": "Bad Type"}]},
                       headers=auth).status_code == 422
    leaked = {**doc, "body": "config api_key=sk-THISISASECRETVALUE1234567890"}
    out = client.post("/v1/knowledge/documents", json={"documents": [leaked]}, headers=auth).json()
    assert out["accepted"] == 0 and "rejected" in out["results"][0]


def test_import_copies_a_host_store_read_only_into_an_empty_store(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "host.db"))
    rag.ensure_rag_schema()
    rag.ingest_document(source_type="market_event", source_key="e1", title="SIMULATED event",
                        body="Banks rallied on credit growth.", published_at="2026-10-01T07:00:00Z")
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "aiad.db"))
    counts = rag.import_from_sqlite(str(tmp_path / "host.db"))
    assert counts["rag_documents"] == 1 and counts["rag_revisions"] == 1 and counts["rag_chunks"] >= 1
    assert rag.search_knowledge("credit growth banks")["count"] == 1
    with pytest.raises(RuntimeError, match="not empty"):
        rag.import_from_sqlite(str(tmp_path / "host.db"))


def test_merge_import_adds_only_missing_documents_and_keeps_aiad_copies(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "host.db"))
    rag.ensure_rag_schema()
    rag.ingest_document(source_type="market_event", source_key="shared", title="SIMULATED host copy",
                        body="Host version of the shared story about metals.", published_at="2026-10-01T07:00:00Z")
    rag.ingest_document(source_type="market_event", source_key="host-only", title="SIMULATED host only",
                        body="Pharma exporters gained on a weaker rupee.", published_at="2026-10-01T08:00:00Z")
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "aiad.db"))
    rag.ensure_rag_schema()
    rag.ingest_document(source_type="market_event", source_key="shared", title="SIMULATED AIAD copy",
                        body="AIAD version of the shared story about metals.", published_at="2026-10-02T07:00:00Z")
    rag.ingest_document(source_type="market_event", source_key="aiad-only", title="SIMULATED AIAD only",
                        body="Auto makers reported strong festive bookings.", published_at="2026-10-02T08:00:00Z")

    counts = rag.import_from_sqlite(str(tmp_path / "host.db"), merge=True)

    assert counts["documents_before"] == 2 and counts["documents_added"] == 1 and counts["documents_skipped"] == 1
    assert counts["rag_documents"] == 3
    assert rag.search_knowledge("pharma exporters rupee")["count"] == 1
    assert rag.search_knowledge("festive bookings auto")["count"] == 1
    shared = rag.search_knowledge("shared story metals")
    assert [r["title"] for r in shared["results"]] == ["SIMULATED AIAD copy"]
    again = rag.import_from_sqlite(str(tmp_path / "host.db"), merge=True)
    assert again["documents_added"] == 0 and again["rag_documents"] == 3


# ---- T-194: rank by BM25, not by updated_at ----

def _doc(monkeypatch, key, indexed, title, body, published=None):
    monkeypatch.setattr(rag, "_now_iso", lambda: indexed)
    return rag.ingest_document(source_type="evaluation", source_key=key, title=title, body=body,
                               published_at=published, source_name="SIMULATED test evidence")


def _bm25_corpus(monkeypatch):
    # The relevant document is the OLDEST; two newer documents mention one query word in passing.
    _doc(monkeypatch, "relevant", "2026-10-01T08:00:00+00:00", "Lot size for NIFTY options",
         "The NIFTY options lot size comes from the exchange instrument master; the lot size is not hardcoded.",
         "2026-10-01T07:00:00Z")
    _doc(monkeypatch, "noise-1", "2026-10-03T08:00:00+00:00", "Retention policy",
         "Request logs are kept for thirty days. Size limits apply to uploads and archives of many kinds.",
         "2026-10-01T07:00:00Z")
    _doc(monkeypatch, "noise-2", "2026-10-04T08:00:00+00:00", "Ports",
         "Server serves on 8000 and the Orchestrator on 8001; options for logging are configured separately.",
         "2026-10-01T07:00:00Z")


@pytest.mark.parametrize("as_of", [None, "2026-10-05T00:00:00Z"])
def test_search_ranks_by_bm25_not_recency_live_and_point_in_time(corpus, as_of):
    _bm25_corpus(corpus)
    result = rag.search_knowledge("what is the lot size for options", source_type="evaluation", as_of=as_of)
    ids = [item["documentId"] for item in result["results"]]
    assert ids[0] == "evaluation:relevant", ids
    scores = [item["score"] for item in result["results"]]
    assert scores == sorted(scores, reverse=True) and scores[0] > scores[-1]  # no longer one flat score
    assert result["retrieval"]["version"] == "revision-index-v5-bm25"
    # existing API fields are unchanged
    top = result["results"][0]
    assert set(top) == {"documentId", "title", "symbol", "sourceType", "sourceName", "url", "publishedAt",
                        "score", "confidence", "metadata", "citations"}
    assert set(top["citations"][0]) == {"chunkId", "chunkIndex", "excerpt", "score", "sourceName",
                                        "publishedAt", "indexedAt", "contentHash", "url"}
    assert set(result) == {"query", "limit", "count", "results", "cache", "retrieval"}


@pytest.mark.parametrize("as_of", [None, "2026-10-05T00:00:00Z"])
def test_rare_terms_beat_common_word_overlap(corpus, as_of):
    # Before T-194 every FTS hit got the same score and word overlap (incl. "how/is/the") decided.
    _doc(corpus, "relevant", "2026-10-01T08:00:00+00:00", "Expiry calendar",
         "Expiry calendar dates come from Kite instruments.", "2026-10-01T07:00:00Z")
    _doc(corpus, "noise", "2026-10-02T08:00:00+00:00", "Data notes",
         "How is the data sourced? It is sourced from many places, which is the usual way.",
         "2026-10-02T07:00:00Z")
    ids = [r["documentId"] for r in rag.search_knowledge(
        "how is the expiry calendar sourced", source_type="evaluation", as_of=as_of)["results"]]
    assert ids[0] == "evaluation:relevant", ids


def test_point_in_time_bm25_still_excludes_later_documents(corpus):
    _bm25_corpus(corpus)
    ids = [r["documentId"] for r in rag.search_knowledge(
        "lot size options", source_type="evaluation", as_of="2026-10-02T00:00:00Z")["results"]]
    assert ids == ["evaluation:relevant"]  # noise docs were ingested on 3 and 4 Oct


def test_fts_match_query_and_bm25_normalization():
    assert rag._fts_match_query("What is the NIFTY lot size, lot?") == '"nifty" OR "lot" OR "size"'
    assert rag._fts_match_query("what is the") == ""
    assert rag._normalize_bm25({1: -4.0, 2: -1.0, 3: 0.0}) == {1: 1.0, 2: 0.25, 3: 0.0}
    assert rag._normalize_bm25({}) == {}


def test_url_or_date_only_hits_do_not_outrank_text_hits(corpus):
    corpus.setattr(rag, "_now_iso", lambda: "2026-10-01T08:00:00+00:00")
    rag.ingest_document(source_type="evaluation", source_key="text", title="Expiry calendar",
                        body="Weekly expiry dates come from Kite instruments.", source_name="SIMULATED")
    corpus.setattr(rag, "_now_iso", lambda: "2026-10-02T08:00:00+00:00")
    rag.ingest_document(source_type="evaluation", source_key="url", title="Unrelated note",
                        body="Nothing relevant here at all.", url="https://example.invalid/expiry/expiry",
                        source_name="SIMULATED")
    ids = [r["documentId"] for r in rag.search_knowledge("expiry", source_type="evaluation")["results"]]
    assert ids[0] == "evaluation:text"


def test_search_collapses_one_article_published_under_several_ids(corpus):
    """Committee 5 Oct F8-4: the same article (same URL) under three raw ids takes one top-k slot, not three."""
    for key in ("raw-1", "raw-2", "raw-3"):
        corpus.setattr(rag, "_now_iso", lambda: "2026-10-01T08:00:00+00:00")
        rag.ingest_document(source_type="market_news", source_key=key, title="Crude oil outlook for October",
                            body="Crude oil prices outlook affects refiners.", published_at="2026-10-01T07:00:00Z",
                            source_name="wire", url="https://example.test/crude-oil-outlook")
    corpus.setattr(rag, "_now_iso", lambda: "2026-10-01T08:00:00+00:00")
    rag.ingest_document(source_type="market_news", source_key="other", title="Crude oil stocks fall",
                        body="Crude oil inventories fell this week.", published_at="2026-10-01T06:00:00Z",
                        source_name="wire", url="https://example.test/crude-stocks")
    result = rag.search_knowledge("crude oil", source_type="market_news", limit=5)
    urls = [item["url"] for item in result["results"]]
    assert sorted(urls) == ["https://example.test/crude-oil-outlook", "https://example.test/crude-stocks"]


class _NoFts5(sqlite3.Connection):
    """A SQLite build without the FTS5 module, as the old fallback assumed could exist."""

    def execute(self, sql, *args):
        if "fts5" in str(sql).lower():
            raise sqlite3.OperationalError("no such module: fts5")
        return super().execute(sql, *args)


def test_a_sqlite_without_fts5_fails_loudly_never_ranks_by_date(monkeypatch, tmp_path):
    # T-3269: the no-FTS5 fallback is gone; a store that cannot build its search index is an error, not a quiet
    # date-ordered search that still says it ranked by relevance
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "no-fts.sqlite3"))
    monkeypatch.setattr(rag, "connect_db", lambda path, timeout=3.0: sqlite3.connect(path, timeout=timeout, factory=_NoFts5))
    with pytest.raises(sqlite3.OperationalError, match="fts5"):
        rag.ensure_rag_schema()
    assert not hasattr(rag, "_FTS_ENABLED") and not hasattr(rag, "_REVISION_FTS")
