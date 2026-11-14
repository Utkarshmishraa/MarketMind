"""Synthetic snapshot provenance survives verified archive and restore."""
from datetime import datetime

from market_data import archive
from market_data.options import IST
from market_data.snapshots import SnapshotStore
from market_data.tests.test_archive import AFTER_CLOSE, DAY, chain, env


def test_contract_metadata_survives_archive_restore(env):
    store, tmp = env
    c = chain('NIFTY', 22400)
    ce = c['strikes'][0]['CE']
    ce.update(tradingsymbol='SYNTHETIC_CE', instrument_token=123,
              timestamp='2026-10-05T09:15:03+05:30', iv_source='MODELLED_FROM_QUOTE')
    store.save_chain(datetime(2026, 10, 5, 9, 16, tzinfo=IST), c)
    with store.connect() as conn:
        row = conn.execute('SELECT tradingsymbol, instrument_token, quote_time, iv_source FROM chain_rows WHERE side=? ORDER BY strike', ('CE',)).fetchone()
    assert row == ('SYNTHETIC_CE', 123, '2026-10-05T03:45:03+00:00', 'MODELLED_FROM_QUOTE')
    result = archive.archive_day(DAY, now=AFTER_CLOSE)
    assert result['status'] == 'archived'
    target = SnapshotStore(tmp / 'restored.sqlite3')
    archive.restore_day(DAY, target)
    with target.connect() as conn:
        restored = conn.execute('SELECT tradingsymbol, instrument_token, quote_time, iv_source FROM chain_rows WHERE side=? ORDER BY strike', ('CE',)).fetchone()
    assert restored == row


def test_legacy_snapshot_identity_remains_unknown(env):
    store, _ = env
    store.save_chain(datetime(2026, 10, 5, 9, 15, tzinfo=IST), chain('NIFTY', 22400))
    with store.connect() as conn:
        assert conn.execute('SELECT tradingsymbol, instrument_token, quote_time, iv_source FROM chain_rows LIMIT 1').fetchone() == (None, None, None, None)


def test_option_side_marks_iv_as_modelled():
    from datetime import date
    from market_data.options import option_side
    result = option_side({'last_price': 10, '_tradingsymbol': 'SYNTHETIC_CE', '_instrument_token': 123},
                         strike=100, expiry=date(2026, 10, 27), spot=100,
                         now=datetime(2026, 10, 5, 10, 0, tzinfo=IST), call=True, index=True)
    assert result['instrument_token'] == 123
    assert result['impliedVolatility'] is not None
    assert result['iv_source'] == 'MODELLED_FROM_QUOTE'


def test_archives_without_new_metadata_restore_as_unknown(env):
    import gzip
    import json
    store, tmp = env
    store.save_chain(datetime(2026, 10, 5, 9, 15, tzinfo=IST), chain('NIFTY', 22400))
    archive.archive_day(DAY, now=AFTER_CLOSE)
    folder = archive.day_dir(DAY)
    with gzip.open(folder / 'chain_rows.jsonl.gz', 'rt') as handle:
        rows = [json.loads(line) for line in handle]
    for row in rows:
        for field in ('tradingsymbol', 'instrument_token', 'quote_time', 'iv_source'):
            del row[field]
    manifest = archive.read_manifest(DAY)
    manifest['files']['chain_rows'] = archive._write_jsonl_gz(folder / 'chain_rows.jsonl.gz', rows)
    (folder / 'manifest.json').write_text(json.dumps(manifest))
    target = SnapshotStore(tmp / 'legacy-restored.sqlite3')
    archive.restore_day(DAY, target)
    with target.connect() as conn:
        assert conn.execute('SELECT tradingsymbol, instrument_token, quote_time, iv_source FROM chain_rows LIMIT 1').fetchone() == (None, None, None, None)
