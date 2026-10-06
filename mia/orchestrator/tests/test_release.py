from datetime import datetime
from zoneinfo import ZoneInfo

from orchestrator.release import sample_availability, strategy_validation


def test_samples_blocked_through_market_close():
    # T-360: blocked until the F&O close of the day's schedule era (15:40 since 3 Aug 2026: derivatives trade through
    # the closing auction), 15:30 before.
    for hour, minute in [(9, 0), (9, 15), (10, 0), (15, 20), (15, 29), (15, 30), (15, 39)]:
        assert not sample_availability(datetime(2026, 10, 1, hour, minute, tzinfo=ZoneInfo('Asia/Kolkata')))['enabled']
    assert sample_availability(datetime(2026, 10, 1, 15, 40, tzinfo=ZoneInfo('Asia/Kolkata')))['enabled']
    assert not sample_availability(datetime(2026, 7, 30, 15, 29, tzinfo=ZoneInfo('Asia/Kolkata')))['enabled']
    assert sample_availability(datetime(2026, 7, 30, 15, 30, tzinfo=ZoneInfo('Asia/Kolkata')))['enabled']


def test_holiday_sample_allowed_unknown_calendar_blocked():
    assert sample_availability(datetime(2026, 10, 2, 10, tzinfo=ZoneInfo('Asia/Kolkata')))['enabled']
    assert not sample_availability(datetime(2027, 10, 1, 10, tzinfo=ZoneInfo('Asia/Kolkata')))['enabled']
    assert not sample_availability(datetime(2026, 11, 8, 10, tzinfo=ZoneInfo('Asia/Kolkata')))['enabled']


def test_missing_strategy_report_blocks_release(tmp_path):
    assert not strategy_validation(tmp_path)['passed']


def test_shadow_observation_does_not_bypass_alert_release(tmp_path):
    from dataclasses import replace
    from orchestrator.release import release_status
    from orchestrator.storage import Repository
    from orchestrator.tests.test_runtime import make_settings
    repo = Repository(tmp_path / 'test.db')
    repo.initialize()
    settings = make_settings(tmp_path / 'test.db')
    now = datetime(2026, 10, 5, 10, tzinfo=ZoneInfo('Asia/Kolkata'))
    result = release_status(settings, repo, now)
    assert result['observation']['status'] == 'ENABLED'
    assert result['observation']['market_data_verified'] is False
    assert result['status'] == 'BLOCKED'
    assert not next(g['passed'] for g in result['gates'] if g['code'] == 'LIVE_PROVIDER_AGREEMENT')
    assert release_status(replace(settings, trading_mode='ALERT'), repo, now)['observation']['status'] == 'BLOCKED'


def test_demo_api_rejects_market_session(tmp_path):
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.tests.test_runtime import make_settings
    with TestClient(create_app(make_settings(tmp_path/'test.sqlite3'))) as client:
        with patch('orchestrator.release.sample_availability', return_value={'enabled': False, 'reason': 'MARKET_ACTIVE'}):
            for url in ['/api/orchestrator/demo', '/api/orchestrator/demo/option-chart']:
                assert client.get(url).status_code == 403
