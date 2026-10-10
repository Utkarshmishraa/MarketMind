"""T-567: telemetry and decision evidence out of the trading database (B-performance finding 4).

Every test fails on the pre-T-567 code: telemetry used to be one commit per row in orchestrator.sqlite3, decision
evidence lived (unpruned) in the same file, and there was no migration. Temp databases only; no services, no network.
"""
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_observability import archive as arch
from market_observability import settings
from orchestrator import side_stores
from orchestrator.operations import Operations, TelemetryWriter
from orchestrator.storage import Repository


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv('MIA_ARCHIVE_ROOT', str(tmp_path / 'archive'))
    settings.reload()
    yield
    settings.reload()


def _event(i, ts=None, service='CLIENT'):
    return {'event_id': f'e{i}', 'service': service, 'event': 'http_request',
            'timestamp': ts or datetime.now(timezone.utc).isoformat(), 'data': {'status': 200, 'duration_ms': i % 50}}


def _tables(path):
    conn = sqlite3.connect(path)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


def _snapshot(path):
    return {p.name: p.read_bytes() for p in path.parent.glob(path.name + '*')}


# ── 1. telemetry never touches the trading database ──────────────────────────
def test_telemetry_is_written_to_the_observability_file_not_the_trading_database(tmp_path):
    trading = tmp_path / 'orchestrator.sqlite3'
    repo = Repository(trading)
    repo.initialize()
    with repo.connect() as conn:          # a checkpointed, settled trading file to compare against
        conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    ops = Operations(repo, {})
    before = _snapshot(trading)
    for i in range(50):
        ops.accept(_event(i))
    ops.writer.flush()
    assert len(ops.events(limit=100)) == 50
    assert 'operational_events' not in _tables(trading) and 'operational_reports' not in _tables(trading)
    assert 'decision_evidence' not in _tables(trading)
    assert _snapshot(trading) == before, 'the trading database file changed while only telemetry was written'
    side = side_stores.side_path(trading, 'observability')
    assert side.name == 'orchestrator-observability.sqlite3' and {'operational_events', 'operational_reports'} <= _tables(side)


def test_accept_does_not_write_sqlite_on_the_callers_thread(tmp_path):
    ops = Operations(Repository(tmp_path / 'orchestrator.sqlite3'), {},
                     writer=None)
    ops.writer.flush_seconds, ops.writer.flush_rows = 3600, 10 ** 6     # the background thread stays idle
    calls = []
    real = ops.store.connect
    ops.store.connect = lambda *a, **k: (calls.append(1), real(*a, **k))[1]
    ops.accept(_event(1))
    assert calls == [] and ops.writer.pending() == 1
    ops.store.connect = real


# ── 2. a burst is batched ─────────────────────────────────────────────────────
def test_a_burst_of_1000_events_is_written_in_a_few_commits(tmp_path):
    repo = Repository(tmp_path / 'orchestrator.sqlite3')
    ops = Operations(repo, {})
    commits = {'store': 0, 'trading': 0}
    real_store, real_repo = ops.store.connect, repo.connect

    def counting(kind, real):
        def connect(*a, **k):
            commits[kind] += 1
            return real(*a, **k)
        return connect
    ops.store.connect = counting('store', real_store)
    repo.connect = counting('trading', real_repo)
    for i in range(1000):
        ops.accept(_event(i))
    ops.writer.close()                     # joins the writer thread and flushes the rest
    assert commits['trading'] == 0
    assert 1 <= commits['store'] <= 3 and ops.writer.commits <= 3, commits
    assert ops.writer.written == 1000
    with real_store() as conn:
        assert conn.execute('SELECT COUNT(*) FROM operational_events').fetchone()[0] == 1000


def test_a_full_queue_drops_and_counts_and_never_blocks(tmp_path, caplog):
    store = side_stores.observability_store(tmp_path / 'orchestrator.sqlite3')
    writer = TelemetryWriter(store, flush_seconds=3600, flush_rows=10 ** 6, queue_max=10)
    ops = Operations(Repository(tmp_path / 'orchestrator.sqlite3'), {}, store=store, writer=writer)
    results = []
    for i in range(15):
        ops.accept(_event(i))                       # never raises, never waits
    results = writer.stats()
    assert results['queued'] == 10 and results['dropped'] == 5
    with caplog.at_level(logging.WARNING, logger='orchestrator.operations'):
        writer.flush()
    assert any('telemetry_queue_overflow' in r.getMessage() and '5' in r.getMessage() for r in caplog.records)
    assert ops.summary()['telemetry_writer']['dropped'] == 5
    writer.close()


def test_a_failed_flush_keeps_the_rows_for_the_next_one(tmp_path):
    store = side_stores.observability_store(tmp_path / 'orchestrator.sqlite3')
    writer = TelemetryWriter(store, flush_seconds=3600, flush_rows=10 ** 6, queue_max=100)
    real = store.connect

    def broken(*a, **k):
        raise sqlite3.OperationalError('database is locked')
    store.connect = broken
    for i in range(5):
        writer.put((f'k{i}', datetime.now(timezone.utc).isoformat(), 'CLIENT', 'x', '{}'))
    writer.flush()
    assert writer.pending() == 5 and writer.write_errors == 1 and writer.dropped == 0
    store.connect = real
    writer.flush()
    assert writer.pending() == 0 and writer.written == 5
    writer.close()


# ── 3. retention ──────────────────────────────────────────────────────────────
def _evidence_rows(repo, days):
    now = datetime.now(timezone.utc)
    for age in days:
        for n in range(2):
            created = (now - timedelta(days=age)).replace(hour=4, minute=n).isoformat()
            with repo.evidence.connect() as conn:
                conn.execute('INSERT INTO decision_evidence VALUES (?,?,?)',
                             (f'd-{age}-{n}', created, json.dumps({'age': age, 'n': n})))


def test_retention_archives_then_prunes_old_evidence_and_keeps_it_immutable(tmp_path, monkeypatch):
    monkeypatch.setenv('MIA_RETENTION_DECISION_EVIDENCE_DAYS', '30')
    settings.reload()
    repo = Repository(tmp_path / 'orchestrator.sqlite3')
    repo.initialize()
    _evidence_rows(repo, (45, 40, 2))
    ops = Operations(repo, {})
    result = ops.prune()
    assert result['errors'] == [] and result['evidence']['pruned_rows'] == 4
    with repo.evidence.connect() as conn:
        assert sorted(r[0] for r in conn.execute('SELECT decision_id FROM decision_evidence')) == ['d-2-0', 'd-2-1']
    files = sorted((tmp_path / 'archive').glob('*/*/decision-evidence-*.jsonl.gz'))
    assert len(files) == 2 and all(arch.verify_file(f) for f in files)
    assert repo.decision_evidence('d-2-0') == {'age': 2, 'n': 0}
    with repo.evidence.connect() as conn:                       # the trigger is back after the prune
        with pytest.raises(sqlite3.IntegrityError, match='immutable'):
            conn.execute("DELETE FROM decision_evidence WHERE decision_id='d-2-0'")
    again = ops.prune()
    assert again['evidence']['pruned_rows'] == 0 and again['evidence']['archived_rows'] == 0


def _verified_bundle(root, day):
    """T-489: raw events are pruned only after the session bundles holding them verify; a minimal verifying one."""
    import hashlib
    folder = arch.bundle_folder(root, day)
    folder.mkdir(parents=True)
    (folder / 'ops_events.jsonl.gz').write_bytes(b'x')
    (folder / 'manifest.json').write_text(json.dumps({
        'operations_events': {'status': 'ok'},
        'files': [{'path': 'ops_events.jsonl.gz', 'sha256': hashlib.sha256(b'x').hexdigest(), 'bytes': 1}]}))


def test_retention_prunes_old_telemetry_in_the_observability_file(tmp_path):
    repo = Repository(tmp_path / 'orchestrator.sqlite3')
    ops = Operations(repo, {})
    old_at = datetime.now(timezone.utc) - timedelta(days=20)
    for d in (old_at.date(), old_at.date() + timedelta(days=1)):
        _verified_bundle(tmp_path / 'archive', d.isoformat())
    old = old_at.isoformat()
    for i in range(3):
        ops.accept(_event(i, ts=old))
    ops.accept(_event(99))
    ops.writer.flush()
    result = ops.prune()
    assert result['events']['pruned_rows'] == 3 and result['errors'] == []
    assert [e['event_id'] for e in ops.events()] == ['e99']


def test_retention_waits_for_the_migration(tmp_path):
    ops = Operations(Repository(tmp_path / 'orchestrator.sqlite3'), {})
    ops._migration_thread = object()   # started, not finished
    assert ops.prune_due() is None
    ops.migration = {'complete': True}
    assert ops.prune_due() is not None


# ── 4. the one-time migration ─────────────────────────────────────────────────
def _legacy_trading_db(path, events=2500, evidence=120):
    """The pre-T-567 layout: telemetry and evidence (with its immutability triggers) inside the trading database."""
    conn = sqlite3.connect(path)
    conn.executescript('''
        CREATE TABLE decisions (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload_json TEXT NOT NULL);
        CREATE TABLE decision_evidence (decision_id TEXT PRIMARY KEY REFERENCES decisions(id),
            created_at TEXT NOT NULL, payload_json TEXT NOT NULL);
        CREATE TRIGGER decision_evidence_no_update BEFORE UPDATE ON decision_evidence
            BEGIN SELECT RAISE(ABORT, 'Decision evidence is immutable'); END;
        CREATE TRIGGER decision_evidence_no_delete BEFORE DELETE ON decision_evidence
            BEGIN SELECT RAISE(ABORT, 'Decision evidence is immutable'); END;
        CREATE TABLE operational_events (event_id TEXT PRIMARY KEY, timestamp TEXT NOT NULL,
            service TEXT NOT NULL, event TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE INDEX operational_timestamp ON operational_events(timestamp);
        CREATE TABLE operational_reports (captured_at TEXT PRIMARY KEY, payload TEXT NOT NULL);''')
    now = datetime.now(timezone.utc)
    for i in range(evidence):
        ts = (now - timedelta(minutes=i)).isoformat()
        conn.execute('INSERT INTO decisions VALUES (?,?,?)', (f'd{i}', ts, '{}'))
        conn.execute('INSERT INTO decision_evidence VALUES (?,?,?)', (f'd{i}', ts, json.dumps({'i': i})))
    conn.executemany('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                     [(f'e{i}', (now - timedelta(seconds=i)).isoformat(), 'CLIENT', 'http_request',
                       json.dumps({'event_id': f'e{i}', 'data': {}})) for i in range(events)])
    conn.executemany('INSERT INTO operational_reports VALUES (?,?)',
                     [((now - timedelta(minutes=i)).isoformat(), '{}') for i in range(10)])
    conn.commit()
    conn.close()


def _migrate(repo, **kw):
    return side_stores.migrate_legacy(repo.connect, {'observability': side_stores.observability_store(repo.database_path),
                                                     'evidence': repo.evidence}, pause_s=0, **kw)


def _count(store_or_repo, table):
    with store_or_repo.connect() as conn:
        return conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]


def test_migration_moves_everything_once_and_is_idempotent(tmp_path):
    trading = tmp_path / 'orchestrator.sqlite3'
    _legacy_trading_db(trading)
    repo = Repository(trading)
    first = _migrate(repo)
    assert first['complete'] and first['errors'] == []
    assert first['tables']['operational_events'] == {'status': 'done', 'moved': 2500, 'legacy_rows_at_start': 2500}
    assert first['tables']['decision_evidence']['moved'] == 120
    obs = side_stores.observability_store(trading)
    assert _count(obs, 'operational_events') == 2500 and _count(obs, 'operational_reports') == 10
    assert _count(repo.evidence, 'decision_evidence') == 120
    left = _tables(trading)
    assert not {'operational_events', 'operational_reports', 'decision_evidence'} & left
    assert _count(repo, 'decisions') == 120                       # trading data untouched
    second = _migrate(repo)
    assert second['complete'] and all(t['status'] == 'absent' for t in second['tables'].values())
    assert _count(obs, 'operational_events') == 2500 and _count(repo.evidence, 'decision_evidence') == 120
    assert repo.decision_evidence('d7') == {'i': 7}


def test_an_interrupted_migration_continues_where_it_stopped(tmp_path):
    trading = tmp_path / 'orchestrator.sqlite3'
    _legacy_trading_db(trading)
    repo = Repository(trading)
    calls = {'n': 0}

    def stop_after_two():
        calls['n'] += 1
        return calls['n'] > 2
    part = _migrate(repo, should_stop=stop_after_two)
    assert not part['complete']
    assert repo.decision_evidence('d119') == {'i': 119}          # readable during the move (side file or legacy)
    rest = _migrate(repo)
    assert rest['complete']
    obs = side_stores.observability_store(trading)
    assert _count(obs, 'operational_events') == 2500 and _count(repo.evidence, 'decision_evidence') == 120


def test_a_row_that_differs_in_the_side_file_is_never_deleted(tmp_path):
    trading = tmp_path / 'orchestrator.sqlite3'
    _legacy_trading_db(trading, events=10, evidence=3)
    repo = Repository(trading)
    with repo.evidence.connect() as conn:
        conn.execute('INSERT INTO decision_evidence VALUES (?,?,?)', ('d0', 'x', '{"other": true}'))
    report = _migrate(repo)
    assert not report['complete'] and report['tables']['decision_evidence']['status'] == 'mismatch'
    conn = sqlite3.connect(trading)
    assert [r[0] for r in conn.execute('SELECT decision_id FROM decision_evidence')] == ['d0']   # kept
    conn.close()


def test_the_service_starts_the_migration_and_prunes_only_after_it(tmp_path):
    trading = tmp_path / 'orchestrator.sqlite3'
    _legacy_trading_db(trading, events=30, evidence=5)
    repo = Repository(trading)
    ops = Operations(repo, {})
    ops.start_legacy_migration().join(timeout=30)
    assert ops.migration and ops.migration['complete']
    assert len(ops.events(limit=100)) == 30


def test_cli_migrate_is_idempotent(tmp_path, capsys):
    trading = tmp_path / 'orchestrator.sqlite3'
    _legacy_trading_db(trading, events=5, evidence=2)
    assert side_stores.main(['migrate', '--db', str(trading)]) == 0
    assert side_stores.main(['migrate', '--db', str(trading)]) == 0
    assert '"complete": true' in capsys.readouterr().out


# ── 5. readers still see the data ─────────────────────────────────────────────
def test_new_evidence_goes_to_the_evidence_file_and_readers_find_it(tmp_path):
    trading = tmp_path / 'orchestrator.sqlite3'
    repo = Repository(trading)
    repo.initialize()
    now = datetime.now(timezone.utc).isoformat()
    decision = {'decision_id': 'dx', 'created_at': now, 'instrument': 'NIFTY', 'decision': 'NO_TRADE',
                'data_conflict': False, 'data_confidence': 'LOW', 'mode': 'SHADOW'}
    repo.save_decision(decision, {'analysis': {'k': 1}})
    assert repo.decision_evidence('dx') == {'analysis': {'k': 1}}
    assert 'decision_evidence' not in _tables(trading)
    with repo.evidence.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM decision_evidence').fetchone()[0] == 1


def test_a_failed_evidence_write_rolls_the_decision_back(tmp_path):
    repo = Repository(tmp_path / 'orchestrator.sqlite3')
    repo.initialize()
    now = datetime.now(timezone.utc).isoformat()
    decision = {'decision_id': 'dup', 'created_at': now, 'instrument': 'NIFTY', 'decision': 'NO_TRADE',
                'data_conflict': False, 'data_confidence': 'LOW', 'mode': 'SHADOW'}
    with repo.evidence.connect() as conn:
        conn.execute('INSERT INTO decision_evidence VALUES (?,?,?)', ('dup', now, '{}'))
    with pytest.raises(sqlite3.IntegrityError):
        repo.save_decision(decision, {'analysis': {}})
    assert repo.decision('dup') is None


def test_operations_http_readers_see_batched_rows_at_once(tmp_path):
    ops = Operations(Repository(tmp_path / 'orchestrator.sqlite3'), {})
    ops.writer.flush_seconds = 3600
    app = FastAPI()
    app.include_router(ops.router())
    with TestClient(app) as client:
        assert client.post('/api/operations/events', json=[_event(i) for i in range(5)]).json()['accepted'] == 5
        assert len(client.get('/api/operations/events').json()['items']) == 5
        assert client.get('/api/operations/summary').json()['request_metrics']['CLIENT']['sample_size'] == 5


def test_scripts_find_the_side_files(tmp_path):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
    import session_transfer as st
    trading = tmp_path / 'orchestrator.sqlite3'
    trading.write_bytes(b'')
    cfg = {'databases': {'orchestrator.sqlite3': trading}}
    assert st.ops_db(cfg) == trading                      # before the first T-567 start
    side = tmp_path / 'orchestrator-observability.sqlite3'
    side.write_bytes(b'')
    assert st.ops_db(cfg) == side
    assert st.side_db(trading, 'evidence') == side_stores.side_path(trading, 'evidence')
    assert set(st.SLIM_DATABASES) >= {'orchestrator-observability.sqlite3', 'orchestrator-evidence.sqlite3'}
