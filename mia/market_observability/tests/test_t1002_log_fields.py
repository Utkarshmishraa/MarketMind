"""T-1002 (a): `extra=` fields of a log record (error_class, ids) are rendered in the journald / container JSON line
and in the Operations row, redacted. Before, `log.warning('equity_monitor_failed', extra={'error_class': ...})`
printed only the bare event name, so days of failures never said why."""
import io
import json
import logging
import sys

import pytest

from market_observability import client as obs
from market_observability import settings


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:9/never')
    monkeypatch.delenv('MIA_LOG_CONFIG', raising=False)
    settings.reload()
    handlers = list(logging.getLogger().handlers)
    yield
    logging.getLogger().handlers[:] = handlers
    settings.reload()


def _last_line(stderr):
    return json.loads(stderr.getvalue().strip().splitlines()[-1])


def test_warning_extra_error_class_is_rendered_in_the_journal_line_and_the_operations_row(monkeypatch):
    stderr, sent = io.StringIO(), []
    monkeypatch.setattr(sys, 'stderr', stderr)
    client = obs.configure('TRACKER', sink=sent.append)
    logging.getLogger('trade_tracker.api').warning('equity_monitor_failed',
                                                   extra={'error_class': 'ConnectTimeout', 'trade_id': 't-7'})
    client.close()
    line = _last_line(stderr)
    assert line['message'] == 'equity_monitor_failed'
    assert line['fields'] == {'error_class': 'ConnectTimeout', 'trade_id': 't-7'}
    row = [e for e in sent if e['event'] == 'application_log'][-1]['data']
    assert row['fields']['error_class'] == 'ConnectTimeout' and row['level'] == 'WARNING'


def test_extra_fields_are_redacted_and_credential_named_keys_hidden(monkeypatch):
    stderr, sent = io.StringIO(), []
    monkeypatch.setattr(sys, 'stderr', stderr)
    client = obs.configure('TRACKER', sink=sent.append)
    logging.getLogger('t1002').warning('upstream_failed', extra={
        'error': 'GET https://x/api?access_token=sEcReT-1 failed: Authorization: Bearer abc.def',
        'api_key': 'kEy-2', 'error_class': 'HTTPError'})
    client.close()
    out = stderr.getvalue() + json.dumps(sent)
    assert 'sEcReT-1' not in out and 'kEy-2' not in out and 'abc.def' not in out
    fields = _last_line(stderr)['fields']
    assert fields['api_key'] == '[REDACTED]' and fields['error_class'] == 'HTTPError'
    assert 'access_token=[REDACTED]' in fields['error']


def test_records_without_extra_keep_their_old_shape(monkeypatch):
    stderr = io.StringIO()
    monkeypatch.setattr(sys, 'stderr', stderr)
    client = obs.configure('TRACKER', sink=lambda _: None)
    logging.getLogger('t1002').warning('plain %s', 'warning')
    client.close()
    assert 'fields' not in _last_line(stderr)
