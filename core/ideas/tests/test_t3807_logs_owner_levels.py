"""T-3807 (owner 17 Nov 2026: "(info, warn, alert) levels"): the Logs page filters by the three owner levels and every
row carries its owner level (the one map, shared.observability.levels). Fixture database, fixed clock, no services."""
from datetime import datetime, timedelta, timezone

import pytest

from ideas import operations_logs as logs
from ideas.operations import Operations
from ideas.storage import Repository

NOW = datetime(2026, 11, 17, 6, 0, tzinfo=timezone.utc)


@pytest.fixture
def ops(tmp_path):
    return Operations(Repository(tmp_path / 'orchestrator.sqlite3'), {})


def _row(ops, minutes_ago, service, event, **data):
    at = NOW - timedelta(minutes=minutes_ago)
    ops.accept({'event_id': f'{service}-{event}-{minutes_ago}', 'service': service, 'event': event,
                'timestamp': at.isoformat(), 'data': data})


def _seed(ops):
    _row(ops, 1, 'ORCHESTRATOR', 'application_log', level='INFO', message='kite_margins_read status=OK',
         fields={'x': 1})
    _row(ops, 2, 'TRACKER', 'application_log', level='WARNING', message='quote stale for NIFTY')
    _row(ops, 3, 'ORCHESTRATOR', 'application_log', level='ERROR', message='desk build failed')       # no action: WARN
    _row(ops, 4, 'BATCH_SCHEDULER', 'batch_job_failed', level='ERROR', message='batch_job_failed',
         fields={'job': 'bhavcopy', 'severity': 'INCIDENT'})                                            # past its window
    _row(ops, 5, 'SIGNAL_ENGINE', 'kite_session_invalid', level='INFO', message='kite_session_invalid')
    _row(ops, 6, 'SERVER', 'application_log', level='ERROR', message='disk low', owner_level='ALERT')  # stored by the client
    ops.writer.flush()


def _read(ops, tmp_path, **kw):
    return logs.read(ops.store.connect, tmp_path, now=NOW, since='1h', **kw)


def test_every_row_has_its_owner_level(ops, tmp_path):
    _seed(ops)
    got = {r['message']: r['owner_level'] for r in _read(ops, tmp_path)['items']}
    assert got == {'kite_margins_read status=OK': 'INFO', 'quote stale for NIFTY': 'WARN', 'desk build failed': 'WARN',
                   'batch_job_failed': 'ALERT', 'kite_session_invalid': 'ALERT', 'disk low': 'ALERT'}


@pytest.mark.parametrize('level, want', [
    ('ALERT', {'batch_job_failed', 'kite_session_invalid', 'disk low'}),
    ('WARN', {'batch_job_failed', 'kite_session_invalid', 'disk low', 'quote stale for NIFTY', 'desk build failed'}),
    ('INFO', None),   # everything
])
def test_the_page_filters_by_owner_level(ops, tmp_path, level, want):
    _seed(ops)
    body = _read(ops, tmp_path, level=level)
    assert body['filters']['level'] == level
    shown = {r['message'] for r in body['items']}
    assert shown == (want if want is not None else {r['message'] for r in _read(ops, tmp_path)['items']})


def test_the_python_levels_still_filter_as_before(ops, tmp_path):
    _seed(ops)
    assert {r['message'] for r in _read(ops, tmp_path, level='ERROR')['items']} == \
        {'desk build failed', 'batch_job_failed', 'disk low'}
    with pytest.raises(ValueError):
        _read(ops, tmp_path, level='LOUD')
