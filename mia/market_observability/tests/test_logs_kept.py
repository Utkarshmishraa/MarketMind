"""T-264 / T-265 (ADR-3, ADR-4): warnings keep message + traceback (journald JSON line and the Operations index),
nothing is pruned before a verified archive exists, incident reports stay 400 days. Temp folders only."""
import io
import json
import logging
import os
import sqlite3
import sys
import tarfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from market_observability import archive as arch
from market_observability import client as obs
from market_observability import settings

SECRET = 'access_token=sEcReT-zz9-abc'


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:9/never')
    monkeypatch.delenv('MIA_LOG_CONFIG', raising=False)
    monkeypatch.delenv('MIA_RETENTION_INCIDENT_FILES_DAYS', raising=False)
    settings.reload()
    handlers = list(logging.getLogger().handlers)
    yield
    logging.getLogger().handlers[:] = handlers
    settings.reload()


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


# (5) incidents kept 400 days ──────────────────────────────────────────────────
def test_shipped_config_keeps_incident_files_400_days():
    assert settings.get('retention', 'incident_files_days') == 400
    assert settings.DEFAULTS['retention']['incident_files_days'] == 400


def _incident(folder: Path, day: datetime, name: str) -> Path:
    p = folder / f'{day:%Y%m%d}-101500-{name}.md'
    p.write_text(f'# {name}\n', encoding='utf-8')
    return p


def test_incidents_younger_than_400_days_stay_and_older_ones_are_archived_before_removal(tmp_path):
    folder, root = tmp_path / 'incidents', tmp_path / 'archive'
    folder.mkdir()
    young = _incident(folder, NOW - timedelta(days=399), 'young')
    recent = _incident(folder, NOW - timedelta(days=31), 'month-old')   # was deleted at 30 days before T-265
    old = _incident(folder, NOW - timedelta(days=401), 'old')
    out = arch.archive_files(folder, '*.md', settings.get('retention', 'incident_files_days'), root, 'incidents', NOW)
    assert out['errors'] == [] and young.exists() and recent.exists() and not old.exists()
    (tarball,) = [Path(d['file']) for d in out['days'].values()]
    assert arch.verify_file(tarball)
    with tarfile.open(tarball) as tar:
        assert tar.getnames() == [old.name]


def test_incident_files_are_kept_when_the_tarball_does_not_verify(tmp_path, monkeypatch):
    folder = tmp_path / 'incidents'
    folder.mkdir()
    old = _incident(folder, NOW - timedelta(days=500), 'old')
    monkeypatch.setattr(arch, 'verify_file', lambda path: False)
    out = arch.archive_files(folder, '*.md', 400, tmp_path / 'archive', 'incidents', NOW)
    assert out['pruned_files'] == 0 and out['errors'] and old.exists()
