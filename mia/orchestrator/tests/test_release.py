from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from orchestrator.release import sample_availability, strategy_validation


def test_samples_are_removed_during_all_sessions():
    for date, hour, minute in [
        ('2026-10-01', 9, 0), ('2026-10-01', 9, 15), ('2026-10-01', 10, 0),
        ('2026-10-01', 15, 40), ('2026-07-30', 15, 30), ('2026-10-02', 10, 0),
    ]:
        stamp = datetime.fromisoformat(f'{date}T{hour:02}:{minute:02}:00').replace(tzinfo=ZoneInfo('Asia/Kolkata'))
        result = sample_availability(stamp)
        assert result['enabled'] is False
        assert result['mode'] == 'DISABLED'
        assert result['reason'] == 'UI_SAMPLE_DATA_REMOVED'


def test_sample_data_cannot_be_reenabled_by_session_or_calendar():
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
        with patch('orchestrator.release.sample_availability', return_value={'enabled': False, 'reason': 'UI_SAMPLE_DATA_REMOVED'}):
            for url in ['/api/orchestrator/demo', '/api/orchestrator/demo/option-chart']:
                response = client.get(url)
                assert response.status_code == 403
                assert response.json()['detail'] == 'UI_SAMPLE_DATA_REMOVED'


def test_demo_apis_stay_disabled_after_market_close(tmp_path):
    from fastapi.testclient import TestClient
    from orchestrator.api import create_app
    from orchestrator.tests.test_runtime import make_settings
    with TestClient(create_app(make_settings(tmp_path/'test.sqlite3'))) as client:
        for url in ['/api/orchestrator/demo', '/api/orchestrator/demo/option-chart']:
            response = client.get(url)
            assert response.status_code == 403
            assert response.json()['detail'] == 'UI_SAMPLE_DATA_REMOVED'


def test_legacy_desk_has_no_sample_chart_control_or_demo_request():
    dashboard = Path(__file__).resolve().parents[1] / 'dashboard'
    page = (dashboard / 'index.html').read_text(encoding='utf-8')
    charts = (dashboard / 'option-alerts.js').read_text(encoding='utf-8')
    assert 'sample-option-charts' not in page
    assert 'sample-chart-label' not in page
    assert '/api/orchestrator/demo' not in charts
