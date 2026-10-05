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
