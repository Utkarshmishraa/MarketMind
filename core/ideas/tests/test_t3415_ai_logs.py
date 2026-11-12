"""T-3415 (from T-3414): the ai service's logs reach the central log store through shared.observability.

ai holds no service token. Owner scope rule (the narrowest): a telemetry token opens ideas' events intake only, and only
for the AI service's own rows. Temp token files and a fixture database; no services, no network."""
import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.observability import client as obs
from shared.observability import service_token as st
from shared.observability import settings
from ideas import operations_logs as logs
from ideas.operations import Operations
from ideas.storage import Repository

ROW = {'event_id': 'e1', 'service': 'AI', 'event': 'application_log', 'timestamp': '2026-11-12T16:00:00+00:00',
       'data': {'level': 'ERROR', 'message': 'model call failed'}}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:9/never')
    settings.reload()
    handlers = list(logging.getLogger().handlers)
    yield
    logging.getLogger().handlers[:] = handlers
    settings.reload()


@pytest.fixture
def stack(tmp_path, monkeypatch):
    (tmp_path / 'service-token').write_text('service-secret-1', encoding='utf-8')
    (tmp_path / 'telemetry-token').write_text('telemetry-secret-2', encoding='utf-8')
    monkeypatch.setenv(st.ENV, str(tmp_path / 'service-token'))
    monkeypatch.setenv(st.TELEMETRY_ENV, str(tmp_path / 'telemetry-token'))
    ops = Operations(Repository(tmp_path / 'orchestrator.sqlite3'), {})
    app = FastAPI()
    st.install_service_token_guard(app, 'ideas')
    app.include_router(ops.router())

    async def other():
        return {'ok': True}
    app.add_api_route('/api/ideas/other-write', other, methods=['POST'])   # a write route that is not the intake
    return ops, TestClient(app), tmp_path


def _post(client, body, token, path=st.TELEMETRY_INTAKE):
    return client.post(path, content=json.dumps(body), headers={st.HEADER: token, 'Content-Type': 'application/json'})


def test_the_telemetry_token_posts_ai_rows_and_nothing_else(stack):
    """Old code: ai had no token the intake accepted (401), and AI was an unknown telemetry service."""
    ops, client, state_dir = stack
    assert _post(client, ROW, 'telemetry-secret-2').status_code == 200
    assert _post(client, [ROW, {**ROW, 'event_id': 'e2'}], 'telemetry-secret-2').status_code == 200
    # never as another service, never on another write route, never with a wrong token
    assert _post(client, {**ROW, 'service': 'ORCHESTRATOR'}, 'telemetry-secret-2').status_code == 403
    assert _post(client, [ROW, {**ROW, 'service': 'TRACKER'}], 'telemetry-secret-2').status_code == 403
    assert _post(client, {'ok': 1}, 'telemetry-secret-2', '/api/ideas/other-write').status_code == 401
    assert _post(client, ROW, 'wrong').status_code == 401
    # the service token keeps writing every service's rows, as before
    assert _post(client, {**ROW, 'event_id': 'e3', 'service': 'ORCHESTRATOR'}, 'service-secret-1').status_code == 200
    ops.writer.flush()
    model = logs.read(ops.store.connect, state_dir, since='7d', now=datetime(2026, 11, 12, 16, 5, tzinfo=timezone.utc))
    assert {r['service'] for r in model['items']} >= {'ai'}
    assert 'ai' in model['services'] and 'ai' not in {n['service'] for n in model['not_collected']}


def test_a_telemetry_only_process_sends_the_telemetry_token(tmp_path, monkeypatch):
    """ai's process has only the telemetry token: the telemetry client attaches it; a service keeps its own token."""
    (tmp_path / 'telemetry-token').write_text('telemetry-secret-2', encoding='utf-8')
    monkeypatch.delenv(st.ENV, raising=False)
    monkeypatch.setenv(st.TELEMETRY_ENV, str(tmp_path / 'telemetry-token'))
    assert st.telemetry_headers() == {st.HEADER: 'telemetry-secret-2'}
    assert st.service_headers() == {}                       # never a service writer
    (tmp_path / 'service-token').write_text('service-secret-1', encoding='utf-8')
    monkeypatch.setenv(st.ENV, str(tmp_path / 'service-token'))
    assert st.telemetry_headers() == {st.HEADER: 'service-secret-1'}


def test_an_ai_warning_reaches_the_store_as_ai(tmp_path):
    ops = Operations(Repository(tmp_path / 'o.sqlite3'), {})
    logging.getLogger().handlers[:] = []
    client = obs.configure('AI', sink=ops.accept)
    logging.getLogger('aiad.news.job').warning('news source unreachable')
    client.close()
    logging.getLogger().handlers[:] = []
    ops.writer.flush()
    model = logs.read(ops.store.connect, tmp_path, since='1h', now=datetime.now(timezone.utc) + timedelta(seconds=5))
    assert [(r['service'], r['level']) for r in model['items'] if 'news source' in (r.get('message') or '')] == [('ai', 'WARNING')]
