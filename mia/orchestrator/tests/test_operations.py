from datetime import datetime, timezone
import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_observability.client import RequestTelemetry, sanitize
from orchestrator.operations import Operations
from orchestrator.events import DecisionEvents
from orchestrator.storage import Repository
from orchestrator.watch_market import related_instruments


def test_central_records_are_redacted_versioned_and_summarized(tmp_path):
    ops = Operations(Repository(tmp_path/'ops.db'), {})
    event = {'event_id': 'e1', 'service': 'TRACKER', 'event': 'http_request',
        'timestamp': datetime.now(timezone.utc).isoformat(), 'data': {'duration_ms': 23, 'status': 200,
        'request': {'access_token': 'never-store', 'underlying': 'RELIANCE'}}}
    ops.accept(event);ops.accept(event)
    assert len(ops.events()) == 1
    assert ops.events()[0]['data']['request']['access_token'] == '[REDACTED]'
    assert ops.summary()['request_metrics']['TRACKER']['p95_ms'] == 23
    assert sanitize({'message': 'https://api.telegram.org/bot123:secret/sendMessage'})['message'] == 'https://api.telegram.org/bot[REDACTED]/sendMessage'


# T-1143: the Kite request summary now comes from the shared limiter (tests/test_t1143_kite_usage.py).


def test_request_middleware_preserves_response_and_does_not_capture_accounts(monkeypatch):
    monkeypatch.setenv('MIA_LOGGING_REQUEST_SUCCESS_GET_SAMPLE', '1')   # T-251: fast GETs are sampled by default
    from market_observability import settings; settings.reload()
    class Sink:
        dropped = 0
        def emit(self, event, **data):
            self.event, self.data = event, data
    sink=Sink();app=FastAPI();app.add_middleware(RequestTelemetry, client=sink)
    @app.get('/portfolio')
    def portfolio():
        return {'account': 'private', 'value': 123}
    with TestClient(app) as client:
        response=client.get('/portfolio',headers={'X-Request-ID':'req-123'})
    assert response.json()['account']=='private'
    assert response.headers['x-request-id']=='req-123'
    assert sink.data['response']=={'capture':'METADATA_ONLY'}
    assert sink.data['status']==200


@pytest.mark.asyncio
async def test_sse_fanout_cleanup_and_exact_persisted_event():
    events=DecisionEvents();stream=events.stream()
    assert await anext(stream)==': connected\n\n'
    event={'decision_id':'d1','decision':'ALERT_PE','mode':'PAPER'}
    events.publish(event)
    assert 'ALERT_PE' in await anext(stream)
    await stream.aclose()
    assert not events.listeners


def test_stock_context_is_exact_underlying_plus_benchmark():
    stock={'exchange':'NSE','segment':'NSE','symbol':'RELIANCE','instrument_token':1}
    nifty={'exchange':'NSE','segment':'INDICES','symbol':'NIFTY 50','instrument_token':2}
    wrong={'exchange':'NSE','segment':'NSE','symbol':'RELIANCEFAKE','instrument_token':3}
    selected={'exchange':'NFO','underlying':'RELIANCE'}
    assert related_instruments(selected,[stock,nifty,wrong])==[stock,nifty]
    selected={'exchange':'NFO','underlying':'NIFTY'}
    assert related_instruments(selected,[stock,nifty])==[nifty]


def test_browser_telemetry_batch_is_accepted_and_bad_rows_are_counted(tmp_path):
    """F6-09: the browser client posts one JSON array per few seconds; a single object still works."""
    ops = Operations(Repository(tmp_path/'ops.db'), {})
    app = FastAPI(); app.include_router(ops.router())
    now = datetime.now(timezone.utc).isoformat()
    rows = [{'event_id': f'b{i}', 'service': 'CLIENT', 'event': 'http_request', 'timestamp': now,
             'data': {'status': 200, 'duration_ms': 5}} for i in range(3)]
    rows.append({'event_id': 'bad', 'service': 'NOPE', 'event': 'x', 'timestamp': now})
    with TestClient(app) as client:
        done = client.post('/api/operations/events', json=rows)
        assert done.status_code == 200 and done.json() == {'status': 'accepted', 'accepted': 3, 'rejected': 1}
        assert client.post('/api/operations/events', json=rows[0]).status_code == 200      # single object still fine
        assert client.post('/api/operations/events', json=[rows[3]]).status_code == 422     # nothing valid in the batch
        assert client.post('/api/operations/events', json=[]).status_code == 422
        assert client.post('/api/operations/events', json=rows * 40).status_code == 422     # more than the batch cap
    assert len(ops.events()) == 3


def test_insight_probe_targets_the_local_kite_built_service(monkeypatch):
    """F7-05: the Operations INSIGHT probe is MIA's local Kite-built service (owner 20 Oct: INSIGHT_DATA_BASE_URL is the
    one Insight setting; the remote INSIGHT_API_BASE_URL is retired)."""
    import inspect, orchestrator.api as api
    from orchestrator.operations import probe_targets
    source = inspect.getsource(api.create_app)
    assert "probe_targets(config.insight_data_url" in source   # T-1285: the targets are built in one place
    assert probe_targets("http://market-data:8004", 8001, None, env={}, in_docker=True)["INSIGHT"] == "http://market-data:8004/api/runtime"
    assert "insight_base_url" not in source and "INSIGHT_API_BASE_URL" not in source
