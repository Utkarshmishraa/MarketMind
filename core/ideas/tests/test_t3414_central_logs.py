"""T-3414 (owner 12 Nov 2026): every service's logs in one place, GET /api/ideas/operations/logs.

Fixture databases and temp folders only; a fixed clock for the read; the telemetry transport is a fake sink straight
into Operations.accept (the same path POST /events takes). No services, no network, no Kite."""
import json
import logging
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.observability import client as obs
from shared.observability import settings
from ideas import operations_logs as logs
from ideas.operations import Operations
from ideas.storage import Repository

NOW = datetime(2026, 11, 12, 16, 0, tzinfo=timezone.utc)     # 21:30 IST
SECRET = 'sEcReT-abc123-zz9'


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:9/never')
    settings.reload()
    handlers = list(logging.getLogger().handlers)
    yield
    logging.getLogger().handlers[:] = handlers
    settings.reload()


@pytest.fixture
def ops(tmp_path):
    return Operations(Repository(tmp_path / 'orchestrator.sqlite3'), {})


def _row(ops, minutes_ago, service, event, **data):
    at = NOW - timedelta(minutes=minutes_ago)
    ops.accept({'event_id': f'{service}-{event}-{minutes_ago}', 'service': service, 'event': event,
                'timestamp': at.isoformat(), 'data': data})


def _read(ops, state_dir, **kw):
    ops.writer.flush()
    return logs.read(ops.store.connect, state_dir, now=NOW, **kw)


def test_every_python_service_record_lands_in_the_one_store(ops, tmp_path):
    """A WARNING / ERROR from any service and a named INFO event (a batch job's start and result) reach the store
    through shared.observability and read back under the compose service name; plain INFO does not."""
    for name, logger in (('TRACKER', 'trades.api'), ('SIGNAL_ENGINE', 'collector.service'),
                         ('SERVER', 'broker.kite'), ('INSIGHT_DATA', 'market_data.api')):
        logging.getLogger().handlers[:] = []
        client = obs.configure(name, sink=ops.accept)
        logging.getLogger(logger).warning('%s trouble', name)
        logging.getLogger(logger).info('plain info stays in docker logs')
        client.close()
    logging.getLogger().handlers[:] = []
    client = obs.configure('BATCH_SCHEDULER', sink=ops.accept)
    from jobs.runner import _log_event
    _log_event('batch_job_start', job='bhavcopy', session='2026-11-12', attempt=1)
    _log_event('batch_job_failed', job='bhavcopy', severity='INCIDENT', reason='exit 1')
    client.close()
    ops.writer.flush()
    model = logs.read(ops.store.connect, tmp_path, since='1h')   # real clock: the rows were stamped now
    by_service = {(r['service'], r['level'], r['event']) for r in model['items']}
    for service in ('trades', 'collector', 'broker', 'market-data'):
        assert (service, 'WARNING', 'application_log') in by_service
    assert ('jobs', 'INFO', 'batch_job_start') in by_service
    assert ('jobs', 'ERROR', 'batch_job_failed') in by_service
    assert not any('plain info' in r['message'] for r in model['items'])
    assert model['pinned']['alerts'][0]['event'] == 'batch_job_failed'   # T-3807: an INCIDENT job failure is an ALERT


def test_filters_counts_window_and_search(ops, tmp_path):
    _row(ops, 5, 'ORCHESTRATOR', 'application_log', level='ERROR', message='desk build failed', logger='ideas.desk')
    _row(ops, 10, 'TRACKER', 'application_log', level='WARNING', message='quote stale for NIFTY')
    _row(ops, 20, 'BATCH_SCHEDULER', 'batch_job_result', level='INFO', message='batch_job_result', job='bhavcopy')
    _row(ops, 30, 'SERVER', 'http_request', status=200, path='/x', duration_ms=3)        # not a log line
    _row(ops, 31, 'SERVER', 'http_request', status=503, path='/kite', method='GET')     # a server fault is
    _row(ops, 32, 'SERVER', 'http_request', status=503, path='/kite', unavailable='kite-login')  # expected state: not
    _row(ops, 40, 'CLIENT', 'page_timing', ms=900)                                      # page speed: not a log line
    _row(ops, 90, 'ORCHESTRATOR', 'application_log', level='ERROR', message='old error')  # outside 1 h

    model = _read(ops, tmp_path, since='1h')
    assert [r['message'] for r in model['items']] == [
        'desk build failed', 'quote stale for NIFTY', 'batch_job_result', 'GET /kite answered 503']
    assert model['counts']['ideas'] == {'WARN': 1} and model['counts']['broker'] == {'WARN': 1}   # T-3807: owner levels
    assert model['counts']['jobs'] == {'INFO': 1} and model['counts']['trades'] == {'WARN': 1}
    assert model['window']['label'] == 'last 1h'

    assert [r['service'] for r in _read(ops, tmp_path, since='1h', level='WARNING')['items']] == ['ideas', 'trades', 'broker']
    only = _read(ops, tmp_path, since='1h', service='trades,jobs')
    assert {r['service'] for r in only['items']} == {'trades', 'jobs'}
    assert only['counts']['ideas'] == {'WARN': 1}       # counts cover the whole window, before the filters
    assert [r['message'] for r in _read(ops, tmp_path, since='1h', q='nifty')['items']] == ['quote stale for NIFTY']
    assert [r['message'] for r in _read(ops, tmp_path, since='15m')['items']] == ['desk build failed', 'quote stale for NIFTY']
    assert len(_read(ops, tmp_path, since='today')['items']) == 5          # IST midnight: the 90-min-old row too
    custom = _read(ops, tmp_path, since=(NOW - timedelta(minutes=95)).isoformat(),
                   until=(NOW - timedelta(minutes=60)).isoformat())
    assert [r['message'] for r in custom['items']] == ['old error'] and custom['window']['label'] == 'custom'
    assert len(_read(ops, tmp_path, since='1h', limit=2)['items']) == 2
    assert _read(ops, tmp_path, since='1h', limit=2)['matched'] == 4


def test_bad_window_or_level_is_refused():
    with pytest.raises(ValueError):
        logs.window('yesterday-ish', None, NOW)
    with pytest.raises(ValueError):
        logs.read(lambda: None, None, level='LOUD', now=NOW)


def test_secrets_are_redacted_on_the_way_out(ops, tmp_path):
    _row(ops, 1, 'SERVER', 'application_log', level='ERROR', message=f'login failed access_token={SECRET}',
         fields={'api_key': SECRET, 'note': f'Authorization: Bearer {SECRET}'})
    # an older row written before redaction existed (straight into the table)
    with ops.store.connect() as conn:
        payload = {'event_id': 'raw', 'timestamp': (NOW - timedelta(minutes=2)).isoformat(), 'service': 'TRACKER',
                   'event': 'application_log', 'data': {'level': 'WARNING', 'message': f'password={SECRET}'}}
        conn.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                     ('raw', payload['timestamp'], 'TRACKER', 'application_log', json.dumps(payload)))
    model = _read(ops, tmp_path, since='1h')
    assert len(model['items']) == 2 and SECRET not in json.dumps(model)


def test_incidents_deploys_and_restarts_join_the_stream_and_incidents_are_pinned(ops, tmp_path):
    stamp = lambda d: d.strftime('%Y%m%dT%H%M%SZ')  # noqa: E731
    (tmp_path / 'incidents.jsonl').write_text(
        json.dumps({'at': stamp(NOW - timedelta(minutes=50)), 'last_at': stamp(NOW - timedelta(minutes=8)), 'count': 4,
                    'actions': [{'service': 'collector', 'action': 'handover', 'reason': 'stream down'}]}) + '\n'
        + json.dumps({'at': stamp(NOW - timedelta(hours=5)), 'disk': {'level': 'warn', 'free_gb': 20}}) + '\nnot json\n',
        encoding='utf-8')
    mark = tmp_path / 'last-deploy'
    mark.write_text('x')
    os.utime(mark, ((NOW - timedelta(minutes=12)).timestamp(),) * 2)
    with ops.store.connect() as conn:
        for minutes, pid in ((6, 100), (5, 200)):
            at = (NOW - timedelta(minutes=minutes)).isoformat()
            report = {'captured_at': at, 'services': [{'service': 'TRACKER', 'status': 'UP',
                                                        'runtime': {'pid': pid, 'cpu_seconds': 1}}]}
            conn.execute('INSERT INTO operational_reports VALUES (?,?)', (at, json.dumps(report)))
    model = _read(ops, tmp_path, since='1h')
    kinds = [(r['kind'], r['service'], r['level']) for r in model['items']]
    assert kinds == [('restart', 'trades', 'WARNING'), ('incident', 'watchdog', 'CRITICAL'), ('deploy', 'deploy', 'INFO')]
    pinned = model['pinned']['incidents']
    assert len(pinned) == 1 and 'stream down' in pinned[0]['message'] and pinned[0]['data']['times_seen'] == 4
    assert model['pinned']['alerts'] == []      # incidents are pinned on their own, not twice
    assert 'ai' not in {n['service'] for n in model['not_collected']}   # T-3415: ai's logs reach this store


def test_the_route_answers_and_refuses_bad_input(ops, tmp_path, monkeypatch):
    monkeypatch.setenv('MARKETMIND_STATE_DIR', str(tmp_path))
    _row(ops, 1, 'ORCHESTRATOR', 'application_log', level='WARNING', message='hello')
    app = FastAPI()
    app.include_router(ops.router())
    with TestClient(app) as client:
        ops.writer.flush()
        body = client.get('/api/ideas/operations/logs', params={'since': '7d'}).json()
        assert set(body) >= {'items', 'pinned', 'counts', 'window', 'not_collected'}
        assert client.get('/api/ideas/operations/logs', params={'level': 'LOUD'}).status_code == 422
        assert client.get('/api/ideas/operations/logs', params={'limit': 0}).status_code == 422
