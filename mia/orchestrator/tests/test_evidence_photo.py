import pytest
from orchestrator.evidence_image import render


def evidence():
    return {'decision_id': 'decision', 'created_at': '2026-10-01T05:00:00+00:00',
            'analysis': {'underlying_candles': {'5m': [
                {'close_time': '2026-10-01T04:55:00+00:00', 'open': 23000,
                 'high': 23020, 'low': 22990, 'close': 23010}]}}}


def test_image_is_deterministic_and_rejects_future():
    frozen = evidence()
    assert render(frozen) == render(frozen)
    assert render(frozen).startswith(b'\x89PNG')
    frozen['analysis']['underlying_candles']['5m'][0]['close_time'] = '2026-10-01T05:05:00+00:00'
    with pytest.raises(ValueError, match='Future'):
        render(frozen)
