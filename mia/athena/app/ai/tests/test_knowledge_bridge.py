import httpx
from src.services import knowledge_bridge as bridge
from src.services import knowledge_client


def _capture(monkeypatch, locked=False):
    sent = []
    def publish(documents):
        sent.extend(documents)
        return {'accepted': 0 if locked else len(documents), 'rejected': 0, 'locked': locked}
    monkeypatch.setattr(knowledge_client, 'publish', publish)
    return sent


def test_http_intake_idempotent_and_published_to_aiad_without_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv('DB_PATH', str(tmp_path/'knowledge.db'))
    sent = _capture(monkeypatch)
    item = {'decision_id':'one','created_at':'2026-10-01T10:00:00Z','instrument':'NIFTY','mode':'SHADOW',
            'decision':'NO_TRADE','reasons':['Provider conflict'],'access_token':'MUST_NOT_INDEX'}
    def handler(request):
        return httpx.Response(200, json={'items':[item] if 'history' in request.url.path else []})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        bridge.sync_once(client)
        bridge.sync_once(client)
    with knowledge_client._connect_db() as connection:
        assert connection.execute('SELECT COUNT(*) FROM rag_intake').fetchone()[0] == 1
    assert len(sent) == 1 and sent[0]['source_type'] == 'orchestrator_decision'
    assert 'MUST_NOT_INDEX' not in sent[0]['body'] and 'Provider conflict' in sent[0]['body']
    assert bridge.status()['queue']['INDEXED'] == 1


def test_aiad_outage_keeps_job_pending_until_it_returns(monkeypatch, tmp_path):
    monkeypatch.setenv('DB_PATH', str(tmp_path/'knowledge.db'))
    bridge.schema()
    bridge.enqueue('orchestrator_decision', 'one', {'created_at':'2026-10-01T10:00:00Z','decision':'NO_TRADE'})
    _capture(monkeypatch, locked=True)
    assert bridge.drain() == 0
    assert bridge.status()['queue']['PENDING'] == 1
    _capture(monkeypatch)
    assert bridge.drain() == 1
