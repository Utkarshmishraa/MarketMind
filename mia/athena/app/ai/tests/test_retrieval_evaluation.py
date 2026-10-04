from src.services.retrieval_evaluation import evaluate_rankings


def test_ranking_metrics_deduplicate_and_handle_unanswerable():
    cases = [{'id':'a','category':'company','expected_document_ids':['one','two']},
             {'id':'b','category':'unknown','expected_document_ids':[]}]
    result = evaluate_rankings(cases, {'a':['wrong','one','one'], 'b':['wrong']}, {'a':2,'b':10}, k=3)
    assert result['mean_recall_at_k'] == .5
    assert result['mean_reciprocal_rank'] == .5
    assert result['unanswerable_false_result_rate'] == 1
    assert result['p95_ms'] == 10


def test_fallback_abstains_on_unrelated_hash_matches(monkeypatch, tmp_path):
    from src.services import rag_repository as rag
    monkeypatch.setenv('DB_PATH', str(tmp_path/'evaluation.db'))
    monkeypatch.setattr(rag, '_BOOTSTRAPPED', True)
    rag.ingest_document(source_type='evaluation', source_key='oil', title='Oil import costs',
        body='Crude energy prices affect Indian imports.', published_at='2026-10-01T07:00:00Z')
    original = rag._ensure_db
    def ensure(*args, **kwargs):
        result = original(*args, **kwargs)
        rag._FTS_ENABLED = False
        return result
    monkeypatch.setattr(rag, '_ensure_db', ensure)
    assert rag.search_knowledge('Mars settlement weather', source_type='evaluation')['count'] == 0
    assert rag.search_knowledge('oil imports', source_type='evaluation')['count'] == 1
