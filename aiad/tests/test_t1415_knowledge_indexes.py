"""T-1415: the knowledge metrics' newest-activity MAX and the operations summary's "indexed since" count are index
seeks. On the 22 Oct copy (17.6 k documents) both scanned every document (4-7 ms each). Fails on the old schema."""
from aiad.knowledge import store as rag


def _plan(sql, args=()):
    with rag._connect_db() as conn:
        return " | ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))


def _corpus(monkeypatch, tmp_path):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    rag.ensure_rag_schema()


def test_schema_creates_both_indexes(monkeypatch, tmp_path):
    _corpus(monkeypatch, tmp_path)
    with rag._connect_db() as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='rag_documents'")}
    assert {"idx_rag_documents_indexed_at", "idx_rag_documents_seen"} <= names


def test_indexed_since_is_an_index_seek(monkeypatch, tmp_path):
    _corpus(monkeypatch, tmp_path)
    plan = _plan(rag.INDEXED_SINCE_SQL, ("2026-10-22T00:00:00+00:00",))
    assert "idx_rag_documents_indexed_at" in plan and not plan.startswith("SCAN"), plan


def test_latest_activity_uses_the_expression_index(monkeypatch, tmp_path):
    _corpus(monkeypatch, tmp_path)
    plan = _plan(rag.LATEST_ACTIVITY_SQL)
    assert "idx_rag_documents_seen" in plan, plan
    rag.ingest_document(source_type="evaluation", source_key="k", title="t", body="b",
                        published_at="2026-10-22T07:00:00+00:00", source_name="SIMULATED test evidence")
    metrics = rag.get_metrics()
    assert metrics["documents"]["count"] == 1
