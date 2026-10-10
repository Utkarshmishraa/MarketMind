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


def test_summary_reports_market_data_gateway_rate_against_configured_family_budget(tmp_path):
    """T-287: Operations must expose observed gateway request volume without instrument symbols or credentials."""
    ops = Operations(Repository(tmp_path/'ops.db'), {})
    now = datetime.now(timezone.utc)
    for i, family in enumerate(('quote', 'quote', 'historical')):
        ops.accept({'event_id': f'kite-{i}', 'service': 'INSIGHT_DATA', 'event': 'kite_market_request',
                    'timestamp': now.isoformat(),
                    'data': {'endpoint_family': family, 'status': 200, 'duration_ms': 12}})
    usage = ops.summary()['market_data_requests']
    assert usage['requests_last_minute'] == 3
    assert usage['peak_requests_per_minute_last_hour'] == 3
    assert usage['per_family']['quote']['requests_last_minute'] == 2
    assert usage['per_family']['quote']['configured_target_per_minute'] == 48
    assert 'instrument' not in str(usage).lower()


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


def test_deferred_service_is_not_a_failure_but_an_unreachable_required_one_is(tmp_path):
    """F7-10: Notifier not deployed while forwarding is deferred reads NOT_DEPLOYED, not UNAVAILABLE."""
    ops = Operations(Repository(tmp_path/'ops.db'), {'NOTIFIER': 'http://127.0.0.1:9/api/runtime',
                     'TRACKER': 'http://127.0.0.1:9/api/runtime'}, deferred={'NOTIFIER'})
    report = asyncio.run(ops.probe())
    status = {row['service']: row for row in report['services']}
    assert status['NOTIFIER']['status'] == 'NOT_DEPLOYED' and 'deferred' in status['NOTIFIER']['note']
    assert status['TRACKER']['status'] == 'UNAVAILABLE'


def test_insight_probe_targets_the_local_kite_built_service(monkeypatch):
    """F7-05: the Operations INSIGHT probe is the local :8004 service unless INSIGHT_OPTION_BASE_URL says otherwise."""
    import inspect, orchestrator.api as api
    source = inspect.getsource(api.create_app)
    assert "config.insight_option_base_url or 'http://127.0.0.1:8004'}/api/runtime" in source
    assert "'INSIGHT': f\"{config.insight_base_url" not in source


def test_deferred_service_probe_uses_a_short_timeout(tmp_path, monkeypatch):
    """UI committee: an absent deferred Notifier must not burn the 3 s default timeout on every 60 s probe."""
    import httpx
    seen = {}

    async def fake_get(self, url, **kwargs):
        seen[url] = kwargs.get('timeout')
        return httpx.Response(200, json={'pid': 1, 'cpu_seconds': 1.0}, request=httpx.Request('GET', url))
    monkeypatch.setattr(httpx.AsyncClient, 'get', fake_get)
    ops = Operations(Repository(tmp_path/'ops.db'), {'NOTIFIER': 'http://n/api/runtime', 'TRACKER': 'http://t/api/runtime'},
                     deferred={'NOTIFIER'})
    asyncio.run(ops.probe())
    assert seen['http://n/api/runtime'] == 0.5 and seen['http://t/api/runtime'] == 3
