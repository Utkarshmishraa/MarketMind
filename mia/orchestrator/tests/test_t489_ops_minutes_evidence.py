"""T-489: Operations events get one-minute aggregates and are pruned only after the session bundle verifies;
decision evidence is stored compressed, with the immutability triggers unchanged.

Every test fails on the pre-T-489 code: there was no operational_minutes table or fold, archive_operations pruned
raw events with no bundle check, and evidence was stored as plain TEXT. Temp databases and folders only.
"""
import gzip
import hashlib
import json
import random
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from market_observability import archive as arch
from market_observability import settings
from market_observability.ops_minutes import minute_stats
from orchestrator import side_stores
from orchestrator.operations import Operations
from orchestrator.storage import Repository

NOW = datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc)   # cutoff for a 14-day window: 2026-09-26
TUE = '2026-09-22'      # NSE session (Tuesday); its UTC day also holds the first 05:30 h of Wed 2026-09-23
SAT = '2026-09-19'      # weekend: no bundle is expected for Sat 19 / Sun 20
SUN_BEFORE_HOLIDAY = '2026-09-13'   # Mon 2026-09-14 is an NSE holiday in mia/config/market_calendar.json


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv('MIA_ARCHIVE_ROOT', str(tmp_path / 'archive'))
    settings.reload()
    arch._BUNDLE_PASSED.clear()
    yield
    settings.reload()


def _bundle(root, day, ops_status='ok'):
    folder = arch.bundle_folder(root, day)
    folder.mkdir(parents=True)
    body = f'events of {day}'.encode()
    (folder / 'ops_events.jsonl.gz').write_bytes(body)
    (folder / 'manifest.json').write_text(json.dumps({
        'session_date': day, 'operations_events': {'status': ops_status},
        'files': [{'path': 'ops_events.jsonl.gz', 'sha256': hashlib.sha256(body).hexdigest(), 'bytes': len(body)}]}))
    return folder


def _ops(tmp_path):
    repo = Repository(tmp_path / 'orchestrator.sqlite3')
    repo.initialize()
    return repo, Operations(repo, {})


def _add_events(ops, day, n=6, prefix='e'):
    """n events in two minutes of `day` (UTC): statuses 200/404/503 and durations 10..60 ms, one streaming."""
    rows = []
    for i in range(n):
        ts = f'{day}T04:{15 + i % 2:02d}:{i:02d}.000000+00:00'
        data = {'status': (200, 404, 503)[i % 3], 'duration_ms': 10 * (i + 1)}
        if i == n - 1:
            data['streaming'] = True
        rows.append((f'{prefix}-{day}-{i}', ts, 'SERVER', 'http_request',
                     json.dumps({'event_id': f'{prefix}-{day}-{i}', 'data': data})))
    with ops.store.connect() as conn:
        conn.executemany('INSERT INTO operational_events VALUES (?,?,?,?,?)', rows)


def _raw(ops, day=None):
    with ops.store.connect() as conn:
        if day:
            return conn.execute('SELECT COUNT(*) FROM operational_events WHERE substr(timestamp,1,10)=?',
                                (day,)).fetchone()[0]
        return conn.execute('SELECT COUNT(*) FROM operational_events').fetchone()[0]


def _stats(ops, day):
    with ops.store.connect() as conn:
        return minute_stats(conn, f'{day}T00:00', f'{day}T23:59:59')


# ── 1. one-minute aggregates ──────────────────────────────────────────────────
def test_pruned_events_are_folded_into_minutes_and_the_totals_do_not_change(tmp_path):
    repo, ops = _ops(tmp_path)
    _bundle(tmp_path / 'archive', TUE)
    _bundle(tmp_path / 'archive', '2026-09-23')
    _add_events(ops, TUE)
    before = _stats(ops, TUE)
    result = ops.prune(now=NOW)
    assert result['errors'] == [] and result['events']['pruned_rows'] == 6 and _raw(ops) == 0
    after = _stats(ops, TUE)
    assert after == before, 'pruning changed the per-minute figures'
    m15, m16 = after
    assert (m15['minute'], m15['events'], m16['events']) == (f'{TUE}T04:15', 3, 3)
    # i = 0,2,4 in :15 -> statuses 200, 503, 404 ; i = 1,3,5 in :16 -> 404, 200, 503 (i=5 streaming)
    assert (m15['server_errors'], m15['client_errors'], m15['duration_n'], m15['duration_sum_ms']) == (1, 1, 3, 90.0)
    assert (m16['duration_n'], m16['duration_sum_ms'], m16['duration_max_ms']) == (2, 60.0, 40)
    with ops.store.connect() as conn:
        assert conn.execute('SELECT SUM(events) FROM operational_minutes').fetchone()[0] == 6


def test_a_late_arrival_is_added_to_the_folded_minute_not_replacing_it(tmp_path):
    repo, ops = _ops(tmp_path)
    _bundle(tmp_path / 'archive', TUE)
    _bundle(tmp_path / 'archive', '2026-09-23')
    _add_events(ops, TUE)
    ops.prune(now=NOW)
    _add_events(ops, TUE, n=1, prefix='late')          # same day and minute, arrives after the day was pruned
    again = ops.prune(now=NOW)
    assert again['events']['pruned_rows'] == 1
    assert [m['events'] for m in _stats(ops, TUE)] == [4, 3]


def test_the_fold_and_the_delete_commit_together(tmp_path):
    repo, ops = _ops(tmp_path)
    _bundle(tmp_path / 'archive', TUE)
    _bundle(tmp_path / 'archive', '2026-09-23')
    _add_events(ops, TUE)
    with ops.store.connect() as conn:
        conn.execute("CREATE TRIGGER block_delete BEFORE DELETE ON operational_events "
                     "BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    result = ops.prune(now=NOW)
    assert result['errors'] and _raw(ops) == 6
    with ops.store.connect() as conn:
        assert conn.execute('SELECT COUNT(*) FROM operational_minutes').fetchone()[0] == 0, \
            'the fold survived a failed delete: those rows would be counted twice'


# ── 2. raw events wait for a verified session bundle ─────────────────────────
def test_nothing_is_pruned_before_any_session_bundle_exists(tmp_path):
    repo, ops = _ops(tmp_path)
    _add_events(ops, TUE)
    result = ops.prune(now=NOW)
    assert _raw(ops) == 6 and result['events']['pruned_rows'] == 0
    assert 'no session bundle exists yet' in result['events']['held'][TUE]
    assert not list((tmp_path / 'archive').glob('*/*/ops-events-*.jsonl.gz'))


def test_a_bundle_that_does_not_verify_holds_the_day(tmp_path):
    repo, ops = _ops(tmp_path)
    _bundle(tmp_path / 'archive', TUE)
    tampered = _bundle(tmp_path / 'archive', '2026-09-23')
    (tampered / 'ops_events.jsonl.gz').write_bytes(b'changed after the manifest')
    _add_events(ops, TUE)
    result = ops.prune(now=NOW)
    assert _raw(ops) == 6
    assert 'bundle-2026-09-23 does not verify' in result['events']['held'][TUE]


def test_a_bundle_without_the_operations_events_holds_the_day(tmp_path):
    repo, ops = _ops(tmp_path)
    _bundle(tmp_path / 'archive', TUE, ops_status='missing')
    _bundle(tmp_path / 'archive', '2026-09-23')
    _add_events(ops, TUE)
    assert 'does not hold the Operations events' in ops.prune(now=NOW)['events']['held'][TUE]
    assert _raw(ops) == 6


def test_a_missing_session_bundle_holds_but_weekends_and_holidays_need_none(tmp_path):
    repo, ops = _ops(tmp_path)
    _bundle(tmp_path / 'archive', '2026-09-01')           # bundles exist on this machine since 1 Sep
    for day in (TUE, SAT, SUN_BEFORE_HOLIDAY):
        _add_events(ops, day)
    result = ops.prune(now=NOW)
    assert result['events']['held'] == {TUE: f'no session bundle for session {TUE}'}
    assert _raw(ops, TUE) == 6 and _raw(ops, SAT) == 0 and _raw(ops, SUN_BEFORE_HOLIDAY) == 0
    assert len(list((tmp_path / 'archive').glob('*/*/ops-events-*.jsonl.gz'))) == 2


def test_the_gate_is_on_by_default_for_every_caller_of_archive_operations(tmp_path):
    """scripts/mm_logs.py `logs archive-ops` calls archive_operations without a gate argument."""
    repo, ops = _ops(tmp_path)
    _add_events(ops, TUE)
    result = arch.archive_operations(ops.store, tmp_path / 'archive', 14, 14, NOW)
    assert TUE in result['held'] and _raw(ops) == 6


# ── 3. decision evidence stored compressed, still immutable ──────────────────
def _candles(seed, n=300):
    rnd, price, out = random.Random(seed), 25000.0, []
    start = datetime(2026, 10, 9, 3, 45, tzinfo=timezone.utc)
    for i in range(n):
        o = price
        price = round(price + rnd.uniform(-12, 12), 2)
        out.append({'timestamp': (start + timedelta(minutes=i)).isoformat(), 'open': o, 'high': max(o, price) + 3.5,
                    'low': min(o, price) - 3.5, 'close': price, 'volume': rnd.randint(0, 50000)})
    return out


def _evidence():
    """Shaped like the live payload: two 300-candle windows plus analysis (W2-P-observability: ~108 KB, mostly candles)."""
    return {'candles': {'5m': _candles(1), '15m': _candles(2)}, 'analysis': {'technical': {'rsi': 51.2}},
            'provider_agreement': True}


def _decision(decision_id):
    return {'decision_id': decision_id, 'created_at': datetime.now(timezone.utc).isoformat(), 'instrument': 'NIFTY',
            'decision': 'NO_TRADE', 'data_conflict': False, 'data_confidence': 'LOW', 'mode': 'SHADOW'}


def test_new_evidence_is_stored_compressed_and_reads_back_identically(tmp_path):
    repo, _ = _ops(tmp_path)
    evidence = _evidence()
    repo.save_decision(_decision('dz'), evidence)
    assert repo.decision_evidence('dz') == evidence
    with repo.evidence.connect() as conn:
        kind, stored = conn.execute("SELECT typeof(payload_json), length(payload_json) FROM decision_evidence").fetchone()
    plain = len(json.dumps(evidence, separators=(',', ':')).encode())
    assert kind == 'blob' and stored * 3 < plain, (stored, plain)
    stats = side_stores.evidence_stats(repo.evidence)
    assert stats['zlib']['rows'] == 1 and stats['zlib']['bytes_per_decision'] == stored


def test_rows_written_before_compression_stay_readable(tmp_path):
    repo, _ = _ops(tmp_path)
    with repo.evidence.connect() as conn:
        conn.execute('INSERT INTO decision_evidence VALUES (?,?,?)', ('old', NOW.isoformat(), '{"plain": 1}'))
    repo.save_decision(_decision('new'), {'z': 2})
    assert repo.decision_evidence('old') == {'plain': 1} and repo.decision_evidence('new') == {'z': 2}
    assert set(side_stores.evidence_stats(repo.evidence)) == {'plain', 'zlib'}


def test_compressed_evidence_is_still_immutable(tmp_path):
    repo, _ = _ops(tmp_path)
    repo.save_decision(_decision('dz'), {'k': 1})
    with repo.evidence.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError, match='immutable'):
            conn.execute("UPDATE decision_evidence SET payload_json = x'00' WHERE decision_id = 'dz'")
    with repo.evidence.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError, match='immutable'):
            conn.execute("DELETE FROM decision_evidence WHERE decision_id = 'dz'")


def test_archived_compressed_evidence_is_plain_json_in_the_archive_file(tmp_path, monkeypatch):
    monkeypatch.setenv('MIA_RETENTION_DECISION_EVIDENCE_DAYS', '30')
    settings.reload()
    repo, ops = _ops(tmp_path)
    evidence = _evidence()
    with repo.evidence.connect() as conn:
        conn.execute('INSERT INTO decision_evidence VALUES (?,?,?)',
                     ('aged', '2026-08-20T05:00:00+00:00', side_stores.encode_evidence(json.dumps(evidence))))
    result = ops.prune(now=NOW)
    assert result['evidence']['pruned_rows'] == 1 and result['evidence']['errors'] == []
    [archived] = (tmp_path / 'archive').glob('*/*/decision-evidence-2026-08-20.jsonl.gz')
    row = json.loads(gzip.open(archived, 'rt').readline())['row']
    assert json.loads(row['payload_json']) == evidence
