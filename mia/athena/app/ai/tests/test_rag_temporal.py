from datetime import datetime, timezone

import pytest
from src.services import rag_repository as rag


@pytest.fixture
def corpus(monkeypatch, tmp_path):
    monkeypatch.setenv('DB_PATH', str(tmp_path/'rag.db'))
    monkeypatch.setattr(rag, '_BOOTSTRAPPED', True)
    rag.ensure_rag_schema()
    return monkeypatch


def add(monkeypatch, key, indexed, published):
    monkeypatch.setattr(rag, '_now_iso', lambda: indexed)
    return rag.ingest_document(source_type='evaluation', source_key=key,
        title='NIFTY volatility evidence', body='Oil volatility affects market context.',
        published_at=published, source_name='Test evidence')


@pytest.mark.parametrize('fts', [True, False])
def test_temporal_filter_excludes_future_publication_and_revision(corpus, fts):
    add(corpus, 'known', '2026-10-01T08:00:00+00:00', '2026-10-01T07:00:00+00:00')
    add(corpus, 'future-news', '2026-10-01T08:00:00+00:00', '2026-10-02T07:00:00+00:00')
    add(corpus, 'late-ingest', '2026-10-02T08:00:00+00:00', '2026-10-01T07:00:00+00:00')
    corpus.setattr(rag, '_FTS_ENABLED', fts)
    result = rag.search_knowledge('volatility', source_type='evaluation', as_of='2026-10-01T10:00:00+00:00')
    assert [item['documentId'] for item in result['results']] == ['evaluation:known']
    assert result['results'][0]['citations'][0]['contentHash']
    assert result['retrieval']['asOf'] == '2026-10-01T10:00:00+00:00'


def test_cutoff_cache_isolation_and_ingestion_invalidation(corpus):
    add(corpus, 'known', '2026-10-01T08:00:00+00:00', '2026-10-01T07:00:00+00:00')
    old = rag.search_knowledge('volatility', source_type='evaluation', as_of='2026-09-30T10:00:00Z')
    assert old['count'] == 0
    current = rag.search_knowledge('volatility', source_type='evaluation')
    assert current['count'] == 1
    add(corpus, 'new', '2026-10-01T09:00:00+00:00', '2026-10-01T08:00:00+00:00')
    assert rag.search_knowledge('volatility', source_type='evaluation')['count'] == 2


def test_naive_cutoff_rejected(corpus):
    with pytest.raises(ValueError, match='timezone'):
        rag.search_knowledge('volatility', as_of='2026-10-01T10:00:00')


def test_freshness_uses_historical_clock():
    assert rag._freshness_score('2026-10-01T08:00:00Z', datetime(2026,10,1,8,tzinfo=timezone.utc)) == 1


def test_old_revision_remains_searchable_after_replacement(corpus):
    add(corpus, 'revision', '2026-10-01T08:00:00+00:00', '2026-10-01T07:00:00+00:00')
    corpus.setattr(rag, '_now_iso', lambda:'2026-10-02T08:00:00+00:00')
    rag.ingest_document(source_type='evaluation', source_key='revision', title='Changed earnings evidence',
        body='New profit results supersede the earlier volatility context.', published_at='2026-10-02T07:00:00Z')
    historical = rag.search_knowledge('volatility', source_type='evaluation', as_of='2026-10-01T10:00:00Z')
    assert historical['results'][0]['title'] == 'NIFTY volatility evidence'
    current = rag.search_knowledge('earnings', source_type='evaluation')
    assert current['results'][0]['title'] == 'Changed earnings evidence'
    import sqlite3
    with rag._connect_db() as connection:
        with pytest.raises(sqlite3.IntegrityError, match='immutable'):
            connection.execute('DELETE FROM rag_revisions')
