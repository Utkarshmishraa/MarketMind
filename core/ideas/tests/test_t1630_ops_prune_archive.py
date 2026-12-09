"""T-1630: in Docker the hourly Operations prune never deleted anything, because archive.root was not writable. The
service path (Operations.prune) writes the verified daily archive under archive.root, only then deletes the raw events
older than retention.operations_events_days, and records the run in <archive.root>/prune.json for System > Storage.
Fixture databases and temp folders only; no services, no network, no Kite."""
import gzip
import json
from datetime import datetime, timedelta, timezone

import pytest

from shared.observability import archive as arch
from shared.observability import settings
from ideas.operations import PRUNE_RECORD_NAME, Operations
from ideas.side_stores import observability_store
from ideas.storage import Repository

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:9/never')
    monkeypatch.delenv('MM_ARCHIVE_ROOT', raising=False)
    monkeypatch.delenv('MM_RETENTION_OPERATIONS_EVENTS_DAYS', raising=False)
    settings.reload()
    yield
    settings.reload()


def _repo(tmp_path, ages=(40, 20, 8, 6, 2)):
    repo = Repository(tmp_path / 'orchestrator.sqlite3')
    Operations(repo, {})
    with observability_store(repo.database_path).connect() as conn:
        for age in ages:
            for n in range(4):
                ts = (NOW - timedelta(days=age)).replace(hour=4 + n).isoformat()
                conn.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                             (f'e-{age}-{n}', ts, 'SERVER', 'http_request', json.dumps({'age': age})))
    return repo


def _ages(repo):
    with observability_store(repo.database_path).connect() as conn:
        return sorted({int(r[0].split('-')[1]) for r in conn.execute('SELECT event_id FROM operational_events')})


def test_prune_writes_the_verified_archive_then_deletes_only_events_older_than_retention(tmp_path, monkeypatch):
    root = tmp_path / 'orchestrator-state' / 'archive'
    monkeypatch.setenv('MM_ARCHIVE_ROOT', str(root))
    settings.reload()
    keep = int(settings.get('retention', 'operations_events_days'))
    assert keep == 7                                      # T-2972 (owner 6 Nov 2026): the shipped rule this test proves
    repo = _repo(tmp_path)
    result = Operations(repo, {}).prune(now=NOW)
    assert result['errors'] == []
    assert _ages(repo) == [2, 6]                           # 40, 20 and 8 days old: gone; 6 and 2 days old: kept
    assert result['events']['archived_rows'] == result['events']['pruned_rows'] == 12
    files = sorted(root.glob('*/*/ops-events-*.jsonl.gz'))
    assert len(files) == 3 and all(arch.verify_file(f) for f in files)
    archived = {json.loads(line)['row']['event_id'] for f in files for line in gzip.open(f, 'rt', encoding='utf-8')}
    assert archived == {f'e-{a}-{n}' for a in (40, 20, 8) for n in range(4)}   # every deleted row is in the archive
    record = json.loads((root / PRUNE_RECORD_NAME).read_text(encoding='utf-8'))
    assert record['schema'] == 'mm.ops_prune.v1' and record['ok'] is True and record['failed'] == []
    assert record['events_archived'] == record['events_pruned'] == 12
    assert record['removed'] == sorted((NOW - timedelta(days=a)).date().isoformat() for a in (40, 20, 8))
    # idempotent: a second run finds nothing new and deletes nothing more
    again = Operations(repo, {}).prune(now=NOW)
    assert again['events']['pruned_rows'] == 0 and _ages(repo) == [2, 6]
    assert len(list(root.glob('*/*/ops-events-*.jsonl.gz'))) == 3


def test_an_unwritable_archive_root_deletes_nothing_and_leaves_no_ok_record(tmp_path, monkeypatch):
    blocker = tmp_path / 'read-only-fs'
    blocker.write_text('x')                                # a file where the folder should be: mkdir fails
    monkeypatch.setenv('MM_ARCHIVE_ROOT', str(blocker / 'archive'))
    settings.reload()
    repo = _repo(tmp_path)
    result = Operations(repo, {}).prune(now=NOW)
    assert result['errors'] and _ages(repo) == [2, 6, 8, 20, 40]
    assert not (blocker / 'archive' / PRUNE_RECORD_NAME).exists()


def test_a_failed_day_is_recorded_with_its_day(tmp_path, monkeypatch):
    root = tmp_path / 'archive'
    monkeypatch.setenv('MM_ARCHIVE_ROOT', str(root))
    settings.reload()
    monkeypatch.setattr(arch, '_read_keys', lambda *a, **k: None)      # the written file "does not verify"
    repo = _repo(tmp_path, ages=(20, 2))
    Operations(repo, {}).prune(now=NOW)
    assert _ages(repo) == [2, 20]
    record = json.loads((root / PRUNE_RECORD_NAME).read_text(encoding='utf-8'))
    assert record['ok'] is False and record['removed'] == []
    assert record['failed'][0]['day'] == (NOW - timedelta(days=20)).date().isoformat()


def test_system_storage_lists_the_archive_with_its_size_and_last_prune(tmp_path, monkeypatch):
    """End to end on a fixture volume folder: the prune writes into <orchestrator-state>/archive, the storage survey
    (real catalogue entries) measures it and reads prune.json, and the System > Storage row shows size and last prune."""
    import importlib.util
    from pathlib import Path
    from ideas import storage_view as sv
    mia = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location('t1630_survey', mia / 'data_backup' / 'storage_survey.py')
    ss = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ss)
    catalogue = json.loads((mia / 'config' / 'storage_stores.json').read_text(encoding='utf-8'))
    stores = [s for s in catalogue['stores'] if s['id'] in ('operations-archive', 'operations-log')]
    volume = tmp_path / 'v' / 'orchestrator-state'
    volume.mkdir(parents=True)
    monkeypatch.setenv('MM_ARCHIVE_ROOT', str(volume / 'archive'))
    settings.reload()
    repo = _repo(volume)
    Operations(repo, {}).prune(now=NOW)
    body = ss.survey(tmp_path / 'v', {'stores': stores}, mia / 'config', now=NOW)
    raw = {r['id']: r for r in body['stores']}
    archive = raw['operations-archive']
    assert archive['state'] == 'ok' and archive['bytes'] > 0 and archive['files'] >= 7   # 3 days x (file + .sha256) + record
    assert archive['first_day'] and archive['last_day']
    assert archive['cleanup']['state'] == 'ok' and archive['cleanup']['removed'] == 3
    today = NOW.astimezone(sv.IST).date().isoformat()
    row = sv._store_row(archive, [], today, NOW)
    assert row['level'] == 'ok' and row['kept_forever'] is True and row['bytes'] == archive['bytes']
    assert row['last_cleanup']['text'].endswith(': 3 day(s) archived')
    log_row = sv._store_row(raw['operations-log'], [], today, NOW)
    assert log_row['last_cleanup']['text'].endswith(': 3 day(s) removed') and log_row['level'] == 'ok'


def test_no_system_page_reads_raw_events_beyond_the_kept_days():
    """T-2972: the 7-day rule is safe only while every raw-event window of the System pages fits inside it."""
    from ideas import reliability_day
    from ideas import ops_board_history
    from shared.observability import page_timing
    keep = int(settings.get('retention', 'operations_events_days'))
    assert ops_board_history.BASELINE_DAYS <= keep and page_timing.MAX_DAYS <= keep and reliability_day.MAX_CACHED_DAYS <= keep


def test_t4247_per_call_kite_rows_keep_two_days_while_other_events_keep_seven(tmp_path, monkeypatch):
    root = tmp_path / 'orchestrator-state' / 'archive'
    monkeypatch.setenv('MM_ARCHIVE_ROOT', str(root))
    settings.reload()
    repo = _repo(tmp_path, ages=(6, 4, 0))                 # http_request rows
    with observability_store(repo.database_path).connect() as conn:
        for age in (6, 4, 0):
            for kind in ('market_data_upstream', 'kite_market_request'):
                ts = (NOW - timedelta(days=age)).replace(hour=5).isoformat()
                conn.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                             (f'k-{age}-{kind}', ts, 'MARKET', kind, json.dumps({'age': age})))
    result = Operations(repo, {}).prune(now=NOW)
    assert result['errors'] == []
    with observability_store(repo.database_path).connect() as conn:
        left = {(r[0], r[1].split('-')[1]) for r in conn.execute('SELECT event, event_id FROM operational_events')}
    assert left == {('http_request', '6'), ('http_request', '4'), ('http_request', '0'),
                    ('market_data_upstream', '0'), ('kite_market_request', '0')}
    assert result['events']['archived_rows'] == result['events']['pruned_rows'] == 4
    files = list(root.glob('*/*/ops-events-*.jsonl.gz'))
    archived = {json.loads(line)['row']['event_id'] for f in files for line in gzip.open(f, 'rt', encoding='utf-8')}
    assert archived == {f'k-{a}-{k}' for a in (6, 4) for k in ('market_data_upstream', 'kite_market_request')}
