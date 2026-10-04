import httpx
from src.services import knowledge_bridge as bridge
from src.services import rag_repository as rag


def test_http_intake_idempotent_and_retryable(monkeypatch,tmp_path):
    monkeypatch.setenv('DB_PATH',str(tmp_path/'knowledge.db'))
    monkeypatch.setattr(rag,'_BOOTSTRAPPED',True)
    item={'decision_id':'one','created_at':'2026-10-01T10:00:00Z','instrument':'NIFTY','mode':'SHADOW',
          'decision':'NO_TRADE','reasons':['Provider conflict'],'access_token':'MUST_NOT_INDEX'}
    def handler(request):
        return httpx.Response(200,json={'items':[item] if 'history' in request.url.path else []})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        bridge.sync_once(client)
        bridge.sync_once(client)
    with rag._connect_db() as connection:
        assert connection.execute('SELECT COUNT(*) FROM rag_intake').fetchone()[0]==1
        body=connection.execute("SELECT body FROM rag_documents WHERE source_type='orchestrator_decision'").fetchone()[0]
        assert 'MUST_NOT_INDEX' not in body
        assert 'Provider conflict' in body
    assert bridge.status()['queue']['INDEXED']==1


def test_restart_drains_pending_job(monkeypatch,tmp_path):
    monkeypatch.setenv('DB_PATH',str(tmp_path/'knowledge.db'))
    monkeypatch.setattr(rag,'_BOOTSTRAPPED',True)
    bridge.schema()
    bridge.enqueue('orchestrator_decision','one',{'created_at':'2026-10-01T10:00:00Z','decision':'NO_TRADE'})
    original=rag.ingest_document
    monkeypatch.setattr(rag,'ingest_document',lambda **kwargs:{'locked':True})
    assert bridge.drain()==0
    assert bridge.status()['queue']['PENDING']==1
    monkeypatch.setattr(rag,'ingest_document',original)
    assert bridge.drain()==1
