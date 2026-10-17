"""T-251 (R-077): keep all logs. Message+traceback logging with redaction, archive-before-prune, journald sizing,
nightly session bundle, coverage. Fixture databases and temp folders only; no services, no network, no Kite."""
import argparse
import gzip
import io
import json
import logging
import os
import sqlite3
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'
sys.path.insert(0, str(SCRIPTS))

from market_observability import archive as arch  # noqa: E402
from market_observability import client as obs  # noqa: E402
from market_observability import settings  # noqa: E402
from market_observability.redact import REDACT, redact_text  # noqa: E402
from orchestrator.operations import Operations  # noqa: E402
from orchestrator.storage import Repository  # noqa: E402

DAY = '2026-10-05'
SECRET = 'sEcReT-abc123-zz9'


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv('MARKET_TELEMETRY_URL', 'http://127.0.0.1:9/never')
    monkeypatch.setenv('MIA_ARCHIVE_ROOT', str(tmp_path / 'archive'))
    settings.reload()
    root_handlers = list(logging.getLogger().handlers)
    umask = os.umask(0o022)
    yield
    os.umask(umask)
    logging.getLogger().handlers[:] = root_handlers
    settings.reload()


# ── ADR-3: message + traceback, redaction ────────────────────────────────────
def test_redact_text_hides_credentials_and_keeps_the_rest():
    text = redact_text(f'link_create_failed id=7 access_token={SECRET} Authorization: Bearer {SECRET} '
                       f'url=https://api.telegram.org/bot123:{SECRET}/send https://u:{SECRET}@host/x')
    assert SECRET not in text
    assert 'link_create_failed id=7' in text
    assert 'Kite token expired' == redact_text('Kite token expired')    # ordinary words are not eaten
    assert redact_text('x' * 50, 10).endswith('[truncated 40 chars]')


def test_redact_pattern_equals_the_session_export_pattern():
    import session_transfer
    assert REDACT.pattern == session_transfer.REDACT.pattern


def _configured(sink):
    root = logging.getLogger()
    root.handlers[:] = []
    return obs.configure('TESTSVC', sink)


def test_log_line_has_message_traceback_service_and_request_id(capsys):
    events = []
    client = _configured(events.append)
    token = obs.request_id.set('req-42')
    try:
        try:
            raise ValueError(f'boom api_key={SECRET}')
        except ValueError:
            logging.getLogger('orchestrator.ideas.router').warning('link_create_failed event_id=%s', 7, exc_info=True)
    finally:
        obs.request_id.reset(token)
    client.close()
    line = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert line['service'] == 'TESTSVC' and line['level'] == 'WARNING' and line['request_id'] == 'req-42'
    assert line['logger'] == 'orchestrator.ideas.router' and line['message'] == 'link_create_failed event_id=7'
    assert line['exc_type'] == 'ValueError' and 'Traceback' in line['traceback'] and 'ValueError: boom' in line['traceback']
    assert SECRET not in json.dumps(line) and 'ts' in line
    record = next(e for e in events if e['event'] == 'application_log')
    assert record['data']['message'] == 'link_create_failed event_id=7'
    assert 'ValueError: boom' in record['data']['traceback'] and SECRET not in json.dumps(record)


def test_operations_keeps_message_and_trimmed_traceback_past_500_chars(tmp_path):
    ops = Operations(Repository(tmp_path / 'ops.db'), {})
    big = 'frame line\n' * 1000
    ops.accept({'event_id': 'a1', 'service': 'ORCHESTRATOR', 'event': 'application_log',
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'data': {'level': 'ERROR', 'message': 'm' * 900 + f' password={SECRET}', 'traceback': big}})
    data = ops.events()[0]['data']
    assert len(data['message']) > 500 and SECRET not in data['message']
    assert 500 < len(data['traceback']) <= int(settings.get('logging', 'traceback_max_chars')) + 60
    assert 'truncated' in data['traceback']


def test_plain_info_stays_out_of_operations_but_warnings_and_events_go_in(capsys):
    events = []
    client = _configured(events.append)
    log = logging.getLogger('athena.app')
    log.info('plain info')
    log.warning('plain warning')
    log.info('with fields', extra={'athena_event': 'operation_completed', 'athena_fields': {'ms': 3}})
    client.close()
    names = [(e['event'], e['data'].get('message')) for e in events]
    assert ('application_log', 'plain info') not in names
    assert ('application_log', 'plain warning') in names and ('operation_completed', 'with fields') in names
    assert 'plain info' in capsys.readouterr().err        # but journald (stderr) still has it: lossless


def test_request_sampling_keeps_errors_writes_and_slow_requests(monkeypatch):
    monkeypatch.setenv('MIA_LOGGING_REQUEST_SUCCESS_GET_SAMPLE', '0.25')
    settings.reload()
    assert obs._request_sample('POST', 200, 3, 'x') == 1.0
    assert obs._request_sample('GET', 500, 3, 'x') == 1.0
    assert obs._request_sample('GET', 200, 5000, 'x') == 1.0
    kept = [obs._request_sample('GET', 200, 3, f'req-{i}') for i in range(2000)]
    share = sum(k is not None for k in kept) / 2000
    assert 0.18 < share < 0.32 and all(k in (None, 0.25) for k in kept)
    assert obs._request_sample('GET', 200, 3, 'req-1') == obs._request_sample('GET', 200, 3, 'req-1')  # deterministic
    monkeypatch.setenv('MIA_LOGGING_REQUEST_SUCCESS_GET_SAMPLE', '1')
    settings.reload()
    assert obs._request_sample('GET', 200, 3, 'req-1') == 1.0


# ── archive-before-prune ─────────────────────────────────────────────────────
# The direct archive_operations calls below test the archive/verify mechanics, so they pass events_gate=None; the
# T-489 session-bundle gate (on by default) is tested in test_t489_ops_minutes_evidence.py.
def _store(repo):
    """T-567: the Operations tables live in the observability file next to the trading database."""
    from orchestrator.side_stores import observability_store
    return observability_store(repo.database_path)


def _ops_repo(tmp_path, days_old=(20, 18, 1)):
    repo = Repository(tmp_path / 'ops.db')
    Operations(repo, {})
    now = datetime.now(timezone.utc)
    with _store(repo).connect() as conn:
        for age in days_old:
            for n in range(3):
                ts = (now - timedelta(days=age)).replace(hour=3 + n).isoformat()
                conn.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                             (f'e-{age}-{n}', ts, 'ATHENA', 'http_request', json.dumps({'n': n, 'age': age})))
            conn.execute('INSERT INTO operational_reports VALUES (?,?)',
                         ((now - timedelta(days=age)).replace(hour=1).isoformat(), json.dumps({'age': age})))
    return repo


def _count(repo, table='operational_events'):
    with _store(repo).connect() as conn:
        return conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]


def test_old_rows_are_archived_verified_then_pruned_and_recent_rows_kept(tmp_path):
    repo = _ops_repo(tmp_path)
    root = tmp_path / 'archive'
    result = arch.archive_operations(_store(repo), root, 14, 14, events_gate=None)
    assert result['errors'] == [] and result['events']['pruned_rows'] == 6 and result['reports']['pruned_rows'] == 2
    assert _count(repo) == 3 and _count(repo, 'operational_reports') == 1
    files = sorted(root.glob('*/*/ops-events-*.jsonl.gz'))
    assert len(files) == 2 and all(arch.verify_file(f) for f in files)
    rows = [json.loads(l) for l in gzip.open(files[0], 'rt')]
    assert len(rows) == 3 and rows[0]['row']['event_id'].startswith('e-')
    assert files[0].parent.name == files[0].name.split('-')[3] and files[0].parent.parent.name == files[0].name.split('-')[2]


def test_prune_is_idempotent_and_late_arrivals_get_a_second_file(tmp_path):
    repo = _ops_repo(tmp_path)
    root = tmp_path / 'archive'
    arch.archive_operations(_store(repo), root, 14, 14, events_gate=None)
    again = arch.archive_operations(_store(repo), root, 14, 14, events_gate=None)
    assert again['events']['archived_rows'] == 0 and again['events']['pruned_rows'] == 0
    old_day = (datetime.now(timezone.utc) - timedelta(days=20)).date().isoformat()
    with _store(repo).connect() as conn:
        conn.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                     ('late-1', old_day + 'T22:00:00+00:00', 'CLIENT', 'late', '{}'))
    late = arch.archive_operations(_store(repo), root, 14, 14, events_gate=None)
    assert late['events']['archived_rows'] == 1 and late['events']['pruned_rows'] == 1
    assert len(list(root.glob(f'*/*/ops-events-{old_day}*.jsonl.gz'))) == 2


def test_nothing_is_pruned_when_the_archive_cannot_be_written(tmp_path, monkeypatch):
    repo = _ops_repo(tmp_path)
    blocker = tmp_path / 'not-a-folder'
    blocker.write_text('x')
    result = arch.archive_operations(_store(repo), blocker / 'sub', 14, 14, events_gate=None)
    assert result['errors'] and _count(repo) == 9
    monkeypatch.setenv('MIA_ARCHIVE_ROOT', str(blocker / 'sub'))
    settings.reload()
    ops = Operations(repo, {})
    ops.prune()          # service path: a bad archive root must also leave every row in place
    assert _count(repo) == 9


def test_nothing_is_pruned_when_verification_fails(tmp_path, monkeypatch):
    repo = _ops_repo(tmp_path)
    monkeypatch.setattr(arch, '_read_keys', lambda *a, **k: None)      # the written file "does not verify"
    result = arch.archive_operations(_store(repo), tmp_path / 'archive', 14, 14, events_gate=None)
    assert result['errors'] and _count(repo) == 9
    assert not list((tmp_path / 'archive').glob('*/*/ops-events-*.jsonl.gz'))


def test_operations_prune_uses_config_windows(tmp_path, monkeypatch):
    repo = _ops_repo(tmp_path)
    monkeypatch.setenv('MIA_ARCHIVE_ROOT', str(tmp_path / 'archive'))
    monkeypatch.setenv('MIA_RETENTION_OPERATIONS_EVENTS_DAYS', '30')
    settings.reload()
    ops = Operations(repo, {})
    ops.prune()
    assert _count(repo) == 9          # nothing older than 30 days: nothing touched


def test_incident_files_are_archived_then_removed_and_bad_archive_keeps_them(tmp_path):
    folder = tmp_path / 'incidents'
    folder.mkdir()
    old = (datetime.now(timezone.utc) - timedelta(days=40)).strftime('%Y%m%d')
    new = datetime.now(timezone.utc).strftime('%Y%m%d')
    for name in (f'{old}-101500-athena.md', f'{old}-111500-tracker.md', f'{new}-101500-x.md'):
        (folder / name).write_text('incident ' + name)
    result = arch.archive_files(folder, '*.md', 30, tmp_path / 'archive', 'incidents')
    assert result['pruned_files'] == 2 and [p.name for p in folder.glob('*.md')] == [f'{new}-101500-x.md']
    tarball = next((tmp_path / 'archive').glob('*/*/incidents-*.tar.gz'))
    assert arch.verify_file(tarball)
    with tarfile.open(tarball) as tar:
        assert sorted(tar.getnames()) == [f'{old}-101500-athena.md', f'{old}-111500-tracker.md']
    (folder / f'{old}-121500-more.md').write_text('more')
    blocked = tmp_path / 'blocked'
    blocked.write_text('x')
    bad = arch.archive_files(folder, '*.md', 30, blocked / 'a', 'incidents')
    assert bad['errors'] and (folder / f'{old}-121500-more.md').exists()


# ── journald drop-in ─────────────────────────────────────────────────────────
def test_journald_dropin_holds_45_days_of_the_measured_peak(tmp_path, monkeypatch):
    import mm_logs
    values = mm_logs.journald_values()
    assert int(values['SystemMaxUse'].rstrip('M')) >= 45 * 360
    assert values['Storage'] == 'persistent' and values['MaxRetentionSec'] == '120day'
    monkeypatch.setenv('MM_JOURNALD_DIR', str(tmp_path / 'j'))
    monkeypatch.setenv('MM_NO_RESTART', '1')
    legacy = tmp_path / 'j' / mm_logs.LEGACY_DROPIN
    legacy.parent.mkdir(parents=True)
    legacy.write_text('[Journal]\nSystemMaxUse=500M\nMaxRetentionSec=30day\n')
    mm_logs.journald_conf(argparse.Namespace(install=True))
    target = tmp_path / 'j' / mm_logs.DROPIN
    assert target.read_text().startswith('# Generated') and 'SystemMaxUse=20480M' in target.read_text()
    assert not legacy.exists()                   # remove the conflicting 500M/30d drop-in
    assert sorted(p.name for p in target.parent.glob('*.conf')) == [mm_logs.DROPIN]
    monkeypatch.setenv('MIA_JOURNALD_SYSTEM_MAX_USE_MB', '4096')
    settings.reload()
    with pytest.raises(SystemExit):              # 4 GB cannot hold 45 days of 360 MB: refused, not written
        mm_logs.journald_values()


def test_simple_yaml_parser_reads_the_shipped_config_like_pyyaml():
    text = settings.config_path().read_text(encoding='utf-8')
    simple = settings.parse_simple_yaml(text)
    try:
        import yaml
    except ImportError:
        pytest.skip('PyYAML not installed')
    assert simple == yaml.safe_load(text)


# ── nightly session bundle ───────────────────────────────────────────────────
@pytest.fixture
def machine(tmp_path, monkeypatch):
    app, etc, logs = tmp_path / 'opt' / 'mia', tmp_path / 'etc', tmp_path / 'log'
    for d in (app / 'orchestrator' / 'data', app / 'config', app / 'replay_lab' / 'reports', etc, logs / 'incidents',
              tmp_path / 'units', tmp_path / 'state'):
        d.mkdir(parents=True, exist_ok=True)
    (etc / 'mia.conf').write_text(f'APP_DIR={app}\nMIA_USER={os.environ.get("USER", "root")}\n')
    (app / 'config' / 'batches.yaml').write_text(f'settings:\n  state_file: {tmp_path / "state" / "state.json"}\n')
    db = sqlite3.connect(app / 'orchestrator' / 'data' / 'orchestrator.sqlite3')
    db.executescript('''
        CREATE TABLE operational_events (event_id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, service TEXT NOT NULL,
            event TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE decision_evidence (decision_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload_json TEXT NOT NULL);
        CREATE TRIGGER no_delete BEFORE DELETE ON decision_evidence BEGIN SELECT RAISE(ABORT, 'immutable'); END;''')
    for d, n in (('2026-10-02', 5), (DAY, 3)):
        for i in range(n):
            db.execute('INSERT INTO decision_evidence VALUES (?,?,?)', (f'{d}-{i}', f'{d}T05:00:00+00:00', 'x' * 100))
            db.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                       (f'{d}-{i}', f'{d}T05:0{i}:00+00:00', 'ORCHESTRATOR', 'http_request', '{"data": {}}'))
    db.commit(); db.close()
    jobs = {j: {DAY: {'status': 'SUCCESS'}} for j in ('market_events', 'insight_archive', 'minute_history', 'scoreboard')}
    (tmp_path / 'state' / 'state.json').write_text(json.dumps({'jobs': jobs}))
    (app / 'replay_lab' / 'reports' / f'scoreboard_{DAY}_{DAY}_live.json').write_text('{"labelled": 5}')
    for key, value in {'SESSION_ETC_DIR': etc, 'SESSION_UNIT_DIR': tmp_path / 'units', 'SESSION_LOG_DIR': logs,
                       'SESSION_ARCHIVE_ROOT': tmp_path / 'arch', 'SESSION_MIRROR': tmp_path / 'mirror' / 'sessions',
                       'SESSION_STUDY_ROOT': tmp_path / 'study'}.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setenv('SESSION_JOURNAL', '0')
    monkeypatch.setenv('SESSION_OWNER', os.environ.get('USER', 'root'))
    monkeypatch.setenv('BUNDLE_BATCHES_ACTIVE', '0')
    for key in ('MIA_REPORTS_DIR', 'MIA_BACKTEST_DATA_DIR'):   # T-919: the reports home comes from the units only
        monkeypatch.delenv(key, raising=False)
    (tmp_path / 'mirror').mkdir()
    import session_bundle
    return session_bundle, tmp_path, app, jobs


def _run(sb, **kw):
    return sb.run(argparse.Namespace(date=kw.get('date', DAY), force=kw.get('force', False), no_wait=True, wait_minutes=None))


def test_bundle_is_complete_checksummed_slimmed_and_mirrored(machine):
    sb, tmp, app, _ = machine
    assert _run(sb) == 0
    folder = sb.bundle_dir(tmp / 'arch', DAY)
    manifest = sb.read_manifest(folder)
    assert manifest['complete'] and manifest['batch_status']['scoreboard'] == 'SUCCESS'
    assert sb.verify_folder(folder) == []
    names = {f['path'] for f in manifest['files']}
    assert {'ops_events.jsonl.gz', f'scoreboard/scoreboard_{DAY}_{DAY}_live.json'} <= names
    assert any(n.endswith('.tgz') for n in names)
    ops = [json.loads(l) for l in gzip.open(folder / 'ops_events.jsonl.gz', 'rt')]
    assert len(ops) == 3 and manifest['operations_events']['rows'] == 3
    tgz = next(folder.glob('*.tgz'))
    with tarfile.open(tgz) as tar:
        member = next(m for m in tar.getmembers() if m.name.endswith('db/orchestrator.sqlite3'))
        copy = tmp / 'copy.sqlite3'
        copy.write_bytes(tar.extractfile(member).read())
        inner = json.loads(tar.extractfile(next(m for m in tar.getmembers() if m.name.endswith('manifest.json'))).read())
    kept = sqlite3.connect(copy).execute('SELECT COUNT(*) FROM decision_evidence').fetchone()[0]
    assert kept == 3 and inner['databases']['db/orchestrator.sqlite3']['slim']['decision_evidence']['total'] == 8
    live = sqlite3.connect(app / 'orchestrator' / 'data' / 'orchestrator.sqlite3')
    assert live.execute('SELECT COUNT(*) FROM decision_evidence').fetchone()[0] == 8          # live DB untouched
    mirrored = sb.bundle_dir(tmp / 'mirror' / 'sessions', DAY)
    assert sb.verify_folder(mirrored) == [] and json.loads((folder / 'mirror-status.json').read_text())['status'] == 'verified'


def test_bundle_reads_the_t567_side_files_after_the_migration(machine):
    """T-567: after the one-time move the day's telemetry comes from orchestrator-observability.sqlite3 and the
    evidence file travels (slimmed to day-1..day+1) in the bundle; the live side files stay untouched."""
    from orchestrator import side_stores
    sb, tmp, app, _ = machine
    trading = app / 'orchestrator' / 'data' / 'orchestrator.sqlite3'
    assert side_stores.main(['migrate', '--db', str(trading)]) == 0
    assert 'operational_events' not in {r[0] for r in sqlite3.connect(trading).execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert _run(sb) == 0
    folder = sb.bundle_dir(tmp / 'arch', DAY)
    manifest = sb.read_manifest(folder)
    assert manifest['complete'] and manifest['operations_events']['rows'] == 3
    assert len([json.loads(l) for l in gzip.open(folder / 'ops_events.jsonl.gz', 'rt')]) == 3
    with tarfile.open(next(folder.glob('*.tgz'))) as tar:
        member = next(m for m in tar.getmembers() if m.name.endswith('db/orchestrator-evidence.sqlite3'))
        copy = tmp / 'evidence-copy.sqlite3'
        copy.write_bytes(tar.extractfile(member).read())
        inner = json.loads(tar.extractfile(next(m for m in tar.getmembers() if m.name.endswith('manifest.json'))).read())
    assert sqlite3.connect(copy).execute('SELECT COUNT(*) FROM decision_evidence').fetchone()[0] == 3
    assert inner['databases']['db/orchestrator-evidence.sqlite3']['slim']['decision_evidence']['total'] == 8
    live = sqlite3.connect(side_stores.side_path(trading, 'evidence'))
    assert live.execute('SELECT COUNT(*) FROM decision_evidence').fetchone()[0] == 8


def test_bundle_journal_is_json_lines_with_credentials_redacted(machine, monkeypatch):
    sb, tmp, *_ = machine
    fake = tmp / 'bin'
    fake.mkdir()
    line = json.dumps({'__REALTIME_TIMESTAMP': '1759650000000000', '_SYSTEMD_UNIT': 'mia-orchestrator.service',
                       'MESSAGE': json.dumps({'level': 'ERROR', 'message': f'x access_token={SECRET}'})})
    (fake / 'line.json').write_text(line + '\n')
    (fake / 'journalctl').write_text(f'#!/bin/sh\ncat "{fake}/line.json"\n')
    (fake / 'journalctl').chmod(0o755)
    monkeypatch.setenv('PATH', f"{fake}:{os.environ['PATH']}")
    monkeypatch.setenv('SESSION_JOURNAL', '1')
    assert _run(sb) == 0
    folder = sb.bundle_dir(tmp / 'arch', DAY)
    text = gzip.open(folder / 'journal.jsonl.gz', 'rt').read()
    assert 'mia-orchestrator' in text and SECRET not in text and '<redacted>' in text
    assert sb.read_manifest(folder)['journal']['lines'] == 1 and sb.verify_folder(folder) == []


def test_bundle_waits_for_batches_and_is_marked_incomplete_then_replaced(machine):
    sb, tmp, app, jobs = machine
    state = tmp / 'state' / 'state.json'
    broken = {j: dict(v) for j, v in jobs.items()}
    broken['scoreboard'] = {DAY: {'status': 'MISSING'}}
    state.write_text(json.dumps({'jobs': {k: v for k, v in broken.items() if k != 'scoreboard'}}))
    (app / 'replay_lab' / 'reports' / f'scoreboard_{DAY}_{DAY}_live.json').unlink()
    assert _run(sb) == 0
    folder = sb.bundle_dir(tmp / 'arch', DAY)
    first = sb.read_manifest(folder)
    assert not first['complete'] and any('scoreboard' in r for r in first['incomplete_reasons'])
    assert (tmp / 'log' / 'incidents').exists() is True
    # batches finish; the next run (08:00) replaces the incomplete bundle
    state.write_text(json.dumps({'jobs': jobs}))
    (app / 'replay_lab' / 'reports' / f'scoreboard_{DAY}_{DAY}_live.json').write_text('{}')
    assert _run(sb) == 0
    assert sb.read_manifest(folder)['complete'] and sb.verify_folder(folder) == []
    assert not list(folder.parent.glob('*.replaced'))
    stamp = sb.read_manifest(folder)['created_at']
    assert _run(sb) == 0 and sb.read_manifest(folder)['created_at'] == stamp      # complete bundle is not redone


def test_bundle_reads_the_scoreboard_from_the_reports_home_the_jobs_write_to(machine):
    """T-919: since T-915 the scoreboard job writes to replay_lab.paths.reports_dir() (MIA_BACKTEST_DATA_DIR/reports
    on a machine with a replay data dir). The bundle reads the same folder, using the services' environment, and does
    not report "no scoreboard output" while the labels sit in the reports home."""
    sb, tmp, app, _ = machine
    (app / 'replay_lab' / 'reports' / f'scoreboard_{DAY}_{DAY}_live.json').unlink()   # the old checkout folder: empty
    home = tmp / 'replay-data' / 'reports'
    home.mkdir(parents=True)
    (home / f'scoreboard_{DAY}_{DAY}_live.json').write_text('{"labelled": 5}')
    unit = tmp / 'units' / 'mia-batches.service'
    unit.write_text(f'[Service]\nEnvironment=MIA_BACKTEST_DATA_DIR={tmp / "replay-data"}\n')
    assert _run(sb) == 0
    manifest = sb.read_manifest(sb.bundle_dir(tmp / 'arch', DAY))
    assert manifest['complete'], manifest['incomplete_reasons']
    assert manifest['scoreboard_files'] == [f'scoreboard_{DAY}_{DAY}_live.json']
    # MIA_REPORTS_DIR wins over the data dir, exactly as for the writers
    explicit = tmp / 'explicit-reports'
    unit.write_text(f'[Service]\nEnvironment=MIA_BACKTEST_DATA_DIR={tmp / "replay-data"}\n'
                    f'Environment=MIA_REPORTS_DIR={explicit}\n')
    import session_transfer
    assert sb.scoreboard_reports_dir(session_transfer.discover(DAY)) == explicit


@pytest.mark.parametrize('env', [{}, {'MIA_BACKTEST_DATA_DIR': '/data/replay'}, {'MIA_REPORTS_DIR': '/data/rep'},
                                 {'MIA_BACKTEST_DATA_DIR': '/data/replay', 'MIA_REPORTS_DIR': '/data/rep'},
                                 {'MIA_BACKTEST_DATA_DIR': '  ', 'MIA_REPORTS_DIR': ''}])
def test_bundle_reports_home_rule_is_the_writers_rule(env, monkeypatch):
    """T-919: replay_lab is not in the root timer snapshot (scripts/install-suite.sh), so session_bundle applies the
    rule itself; this pins it to replay_lab.paths.reports_dir() so the two cannot drift apart."""
    from replay_lab import paths
    import session_bundle
    for key in ('MIA_REPORTS_DIR', 'MIA_BACKTEST_DATA_DIR'):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    writers = paths.reports_dir()
    cfg = {'app_dir': paths.LAB.parent, 'reports_env': {}}
    assert session_bundle.scoreboard_reports_dir(cfg) == writers                 # value in the bundle's own env
    for key in env:
        monkeypatch.delenv(key)
    assert session_bundle.scoreboard_reports_dir({**cfg, 'reports_env': dict(env)}) == writers   # value from the units


def test_bundle_verify_detects_tampering_and_list_shows_it(machine, capsys):
    sb, tmp, *_ = machine
    _run(sb)
    folder = sb.bundle_dir(tmp / 'arch', DAY)
    with open(folder / 'ops_events.jsonl.gz', 'ab') as fh:
        fh.write(b'x')
    assert any('checksum mismatch ops_events' in b for b in sb.verify_folder(folder))
    capsys.readouterr()
    sb.print_bundles()
    assert DAY in capsys.readouterr().out


def test_unreachable_mirror_and_low_disk_warn_but_delete_nothing(machine, monkeypatch):
    sb, tmp, *_ = machine
    monkeypatch.setenv('SESSION_MIRROR', str(tmp / 'no-such-drive' / 'sessions'))
    monkeypatch.setenv('MIA_ARCHIVE_MIN_FREE_GB', '99999999')
    settings.reload()
    assert _run(sb) == 0
    folder = sb.bundle_dir(tmp / 'arch', DAY)
    assert sb.read_manifest(folder)['complete']
    assert json.loads((folder / 'mirror-status.json').read_text())['status'] == 'unavailable'
    incidents = [p.name for p in (tmp / 'log' / 'incidents').glob('*.md')]
    assert any('mirror-unavailable' in n for n in incidents) and any('low-disk' in n for n in incidents)


def test_coverage_reports_ranges_and_gaps(machine, capsys, monkeypatch):
    sb, tmp, *_ = machine
    import mm_logs
    _run(sb)
    monkeypatch.setattr(mm_logs, 'journal_range', lambda: {'available': False, 'note': 'no journald in test'})
    rep = mm_logs.coverage_report()
    assert rep['bundles']['count'] == 1 and rep['bundles']['newest'] == DAY and rep['operations_db']['rows'] == 8
    assert mm_logs.weekday_gaps(['2026-10-01', '2026-10-05']) == ['2026-10-02']          # Fri missing; weekend skipped
    mm_logs.coverage(argparse.Namespace(json=False))
    out = capsys.readouterr().out
    assert 'bundles' in out and 'Operations DB' in out and 'journald' in out
