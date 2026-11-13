"""Credential rotation tests use temporary fake values; never the real credential file."""
import stat
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.services import kite_auth_service as auth


def test_saved_rotation_overrides_worker_startup_environment(monkeypatch, tmp_path):
    saved = tmp_path / '.env.local'
    monkeypatch.setattr(auth, '_ENV_LOCAL', saved)
    monkeypatch.setenv('ZERODHA_ACCESS_TOKEN', 'fake-startup')
    saved.write_text('ZERODHA_ACCESS_TOKEN=fake-rotated\n')
    assert auth._read_env('ZERODHA_ACCESS_TOKEN') == 'fake-rotated'
    saved.write_text('ZERODHA_ACCESS_TOKEN=fake-second-rotation\n')
    assert auth._read_env('ZERODHA_ACCESS_TOKEN') == 'fake-second-rotation'


def test_environment_only_configuration_remains_supported(monkeypatch, tmp_path):
    monkeypatch.setattr(auth, '_ENV_LOCAL', tmp_path / 'missing')
    monkeypatch.setenv('ZERODHA_ACCESS_TOKEN', 'fake-environment')
    assert auth._read_env('ZERODHA_ACCESS_TOKEN') == 'fake-environment'


def test_explicit_empty_saved_value_does_not_revive_stale_environment(monkeypatch, tmp_path):
    saved = tmp_path / '.env.local'
    saved.write_text('ZERODHA_ACCESS_TOKEN=\n')
    monkeypatch.setattr(auth, '_ENV_LOCAL', saved)
    monkeypatch.setenv('ZERODHA_ACCESS_TOKEN', 'fake-old')
    assert auth._read_env('ZERODHA_ACCESS_TOKEN') == ''


def test_persisted_rotation_invalidates_verification_fingerprint(monkeypatch, tmp_path):
    saved=tmp_path/'.env.local'
    monkeypatch.setattr(auth, '_ENV_LOCAL', saved)
    monkeypatch.setattr(auth, '_TOKEN_VALIDITY_CACHE', {'valid':None,'at':0,'fingerprint':''})
    monkeypatch.setattr(auth._time, 'time', lambda:1000)
    # T-3488: the frozen clock is the whole time module, so the shared Kite budget's next slot would never come; the
    # budget itself is covered by test_t3488_auth_kite_budget.py
    monkeypatch.setattr(auth, '_kite_slot', lambda *_a, **_k: None)
    monkeypatch.setenv('ZERODHA_ACCESS_TOKEN','fake-startup')
    calls=[]
    def fake_get(*args, **kwargs):
        calls.append(kwargs['headers']['Authorization'])
        class Response:
            status_code=200
            def json(self): return {'status':'success'}
        return Response()
    monkeypatch.setattr(auth.httpx, 'get', fake_get)
    saved.write_text('ZERODHA_API_KEY=fake-key\nZERODHA_ACCESS_TOKEN=fake-one\n')
    assert auth.verify_token()
    assert auth.verify_token()
    assert len(calls)==1
    saved.write_text('ZERODHA_API_KEY=fake-key\nZERODHA_ACCESS_TOKEN=fake-two\n')
    assert auth.verify_token()
    assert calls==['token fake-key:fake-one','token fake-key:fake-two']


def test_session_export_contains_only_market_data_credentials_and_tracks_rotation(monkeypatch, tmp_path):
    env_file = tmp_path / '.env.local'
    market_data_file = tmp_path / 'market-data' / 'session.env'
    monkeypatch.setattr(auth, '_ENV_LOCAL', env_file)
    monkeypatch.setenv('INSIGHT_KITE_SESSION_FILE', str(market_data_file))

    auth._save_credentials('fake-key', 'fake-token', api_secret='fake-secret')

    exported = market_data_file.read_text(encoding='utf-8')
    lines = exported.splitlines()
    assert lines[:2] == ['ZERODHA_API_KEY=fake-key', 'ZERODHA_ACCESS_TOKEN=fake-token']
    # T-839: plus only the login time of this new session (a time, not a credential)
    assert len(lines) == 3 and lines[2].startswith('ZERODHA_LOGIN_AT=20')
    assert 'fake-secret' not in exported
    assert stat.S_IMODE(market_data_file.stat().st_mode) == 0o600

    auth.disconnect()
    assert not market_data_file.exists()
