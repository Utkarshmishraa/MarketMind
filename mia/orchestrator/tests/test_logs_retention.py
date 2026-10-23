"""T-251 (R-077): keep all logs. Message+traceback logging with redaction, archive-before-prune.
Fixture databases and temp folders only; no services, no network, no Kite."""
import gzip
import json
import logging
import os
from datetime import datetime, timedelta, timezone

import pytest

from market_observability import archive as arch
from market_observability import client as obs
from market_observability import settings
from market_observability.redact import redact_text
from orchestrator.operations import Operations
from orchestrator.storage import Repository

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
    log = logging.getLogger('server.app')
    log.info('plain info')
    log.warning('plain warning')
    log.info('with fields', extra={'log_event': 'operation_completed', 'log_fields': {'ms': 3}})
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
                             (f'e-{age}-{n}', ts, 'SERVER', 'http_request', json.dumps({'n': n, 'age': age})))
            conn.execute('INSERT INTO operational_reports VALUES (?,?)',
                         ((now - timedelta(days=age)).replace(hour=1).isoformat(), json.dumps({'age': age})))
    return repo


def _count(repo, table='operational_events'):
    with _store(repo).connect() as conn:
        return conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]


def test_old_rows_are_archived_verified_then_pruned_and_recent_rows_kept(tmp_path):
    repo = _ops_repo(tmp_path)
    root = tmp_path / 'archive'
    result = arch.archive_operations(_store(repo), root, 14, 14)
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
    arch.archive_operations(_store(repo), root, 14, 14)
    again = arch.archive_operations(_store(repo), root, 14, 14)
    assert again['events']['archived_rows'] == 0 and again['events']['pruned_rows'] == 0
    old_day = (datetime.now(timezone.utc) - timedelta(days=20)).date().isoformat()
    with _store(repo).connect() as conn:
        conn.execute('INSERT INTO operational_events VALUES (?,?,?,?,?)',
                     ('late-1', old_day + 'T22:00:00+00:00', 'CLIENT', 'late', '{}'))
    late = arch.archive_operations(_store(repo), root, 14, 14)
    assert late['events']['archived_rows'] == 1 and late['events']['pruned_rows'] == 1
    assert len(list(root.glob(f'*/*/ops-events-{old_day}*.jsonl.gz'))) == 2


def test_nothing_is_pruned_when_the_archive_cannot_be_written(tmp_path, monkeypatch):
    repo = _ops_repo(tmp_path)
    blocker = tmp_path / 'not-a-folder'
    blocker.write_text('x')
    result = arch.archive_operations(_store(repo), blocker / 'sub', 14, 14)
    assert result['errors'] and _count(repo) == 9
    monkeypatch.setenv('MIA_ARCHIVE_ROOT', str(blocker / 'sub'))
    settings.reload()
    ops = Operations(repo, {})
    ops.prune()          # service path: a bad archive root must also leave every row in place
    assert _count(repo) == 9


def test_nothing_is_pruned_when_verification_fails(tmp_path, monkeypatch):
    repo = _ops_repo(tmp_path)
    monkeypatch.setattr(arch, '_read_keys', lambda *a, **k: None)      # the written file "does not verify"
    result = arch.archive_operations(_store(repo), tmp_path / 'archive', 14, 14)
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


def test_simple_yaml_parser_reads_the_shipped_config_like_pyyaml():
    text = settings.config_path().read_text(encoding='utf-8')
    simple = settings.parse_simple_yaml(text)
    try:
        import yaml
    except ImportError:
        pytest.skip('PyYAML not installed')
    assert simple == yaml.safe_load(text)
