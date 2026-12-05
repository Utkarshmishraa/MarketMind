"""T-264 / T-265 (ADR-3, ADR-4): warnings keep message + traceback (journald JSON line and the Operations index),
nothing is pruned before a verified archive exists, incident reports stay 400 days. Temp folders only."""
import io
import json
import logging
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared.observability import archive as arch
from shared.observability import client as obs
from shared.observability import settings

SECRET = 'access_token=sEcReT-zz9-abc'


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:9/never')
    monkeypatch.delenv('MM_LOG_CONFIG', raising=False)
    monkeypatch.delenv('MIA_LOG_CONFIG', raising=False)
    monkeypatch.delenv('MM_RETENTION_INCIDENT_FILES_DAYS', raising=False)
    settings.reload()
    handlers = list(logging.getLogger().handlers)
    yield
    logging.getLogger().handlers[:] = handlers
    settings.reload()


def test_current_log_settings_win_and_legacy_names_remain_fallbacks(tmp_path, monkeypatch):
    current_config = tmp_path / 'current.yaml'
    current_config.write_text('logging:\n  journal_level: DEBUG\n', encoding='utf-8')
    legacy_config = tmp_path / 'legacy.yaml'
    legacy_config.write_text('logging:\n  journal_level: ERROR\n', encoding='utf-8')
    monkeypatch.setenv('MM_LOG_CONFIG', str(current_config))
    monkeypatch.setenv('MIA_LOG_CONFIG', str(legacy_config))
    monkeypatch.setenv('MM_ARCHIVE_ROOT', str(tmp_path / 'current-archive'))
    monkeypatch.setenv('MIA_ARCHIVE_ROOT', str(tmp_path / 'legacy-archive'))
    monkeypatch.setenv('MIA_RETENTION_OPERATIONS_EVENTS_DAYS', '30')

    cfg = settings.load()

    assert cfg['logging']['journal_level'] == 'DEBUG'
    assert cfg['archive']['root'] == str(tmp_path / 'current-archive')
    assert cfg['retention']['operations_events_days'] == 30


# (1) message + traceback stored: JSON to journald, Operations as index ─────────
def test_forced_warning_keeps_message_and_traceback_in_journald_and_operations(monkeypatch):
    stderr, sent = io.StringIO(), []
    monkeypatch.setattr(sys, 'stderr', stderr)
    client = obs.configure('ORCHESTRATOR', sink=sent.append)
    try:
        raise RuntimeError('feed stalled ' + 'x' * 700 + ' ' + SECRET)
    except RuntimeError:
        logging.getLogger('t264').warning('forced warning: quote feed stalled for %s', 'NIFTY', exc_info=True)
    client.close()
    line = json.loads(stderr.getvalue().strip().splitlines()[-1])
    assert line['level'] == 'WARNING' and line['service'] == 'ORCHESTRATOR'
    assert line['message'] == 'forced warning: quote feed stalled for NIFTY'
    assert line['exc_type'] == 'RuntimeError' and 'Traceback (most recent call last)' in line['traceback']
    assert 'sEcReT' not in stderr.getvalue()
    event = [e for e in sent if e['event'] == 'application_log'][-1]['data']
    assert event['message'] == line['message'] and event['level'] == 'WARNING'
    assert 'RuntimeError: feed stalled' in event['traceback'] and len(event['traceback']) > 500   # not cut to 500
    assert 'sEcReT' not in json.dumps(event)


def test_plain_info_is_journald_only_but_errors_reach_the_index(monkeypatch):
    stderr, sent = io.StringIO(), []
    monkeypatch.setattr(sys, 'stderr', stderr)
    client = obs.configure('ORCHESTRATOR', sink=sent.append)
    logging.getLogger('t264').info('plain info')
    logging.getLogger('t264').error('an error with text')
    client.close()
    assert 'plain info' in stderr.getvalue()
    assert [e['data']['message'] for e in sent] == ['an error with text']


# (2) nothing pruned before it is archived and verified ────────────────────────
@pytest.fixture
def ops_db(tmp_path):
    path = tmp_path / 'orch.sqlite3'

    @contextmanager
    def connect():
        conn = sqlite3.connect(path, timeout=10)
        conn.execute('PRAGMA busy_timeout=30000')
        conn.execute('PRAGMA journal_mode=WAL')
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()
    with connect() as conn:
        conn.execute('CREATE TABLE operational_events (event_id TEXT PRIMARY KEY, timestamp TEXT, service TEXT, '
                     'event TEXT, payload TEXT)')
        for i in range(4):
            conn.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                         (f'old-{i}', f'2026-09-01T0{i}:00:00+00:00', 'ORCHESTRATOR', 'application_log', '{}'))
        conn.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                     ('new', '2026-10-08T05:00:00+00:00', 'ORCHESTRATOR', 'application_log', '{}'))
    return connect


def _count(connect):
    with connect() as conn:
        return conn.execute('SELECT COUNT(*) FROM operational_events').fetchone()[0]


NOW = datetime(2026, 10, 8, 12, tzinfo=timezone.utc)


def test_rows_are_deleted_only_after_the_archive_file_verifies(ops_db, tmp_path):
    out = arch.archive_table_days(ops_db, 'operational_events', 'timestamp', 'event_id', 14, tmp_path / 'a',
                                  'ops-events', NOW)
    assert out['errors'] == [] and out['pruned_rows'] == 4 and _count(ops_db) == 1
    archived = Path(out['days']['2026-09-01']['file'])
    assert arch.verify_file(archived)


def test_a_failed_verification_prunes_nothing(ops_db, tmp_path, monkeypatch):
    monkeypatch.setattr(arch, 'verify_file', lambda path: False)
    out = arch.archive_table_days(ops_db, 'operational_events', 'timestamp', 'event_id', 14, tmp_path / 'a',
                                  'ops-events', NOW)
    assert out['pruned_rows'] == 0 and out['errors'] and _count(ops_db) == 5


def test_an_unwritable_archive_prunes_nothing(ops_db, tmp_path, monkeypatch):
    def broken(*a, **k):
        raise OSError('disk full')
    monkeypatch.setattr(arch, '_fsync_rename', broken)
    out = arch.archive_table_days(ops_db, 'operational_events', 'timestamp', 'event_id', 14, tmp_path / 'a',
                                  'ops-events', NOW)
    assert out['pruned_rows'] == 0 and 'disk full' in out['errors'][0] and _count(ops_db) == 5
