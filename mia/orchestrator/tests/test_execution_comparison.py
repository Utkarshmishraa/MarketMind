"""Synthetic OIL-like early-entry pattern, not verified historical broker records."""
from orchestrator.ideas.trade_attribution import execution_comparison


def idea():
    return {'contract': {'tradingsymbol': 'SYNTHETIC_PE', 'exchange': 'NFO', 'instrument_token': 123},
            'entry': 999, 'stop': 999,  # later recalculation must not become original evidence
            'events': [{'type': 'ACTIVATED', 'at': '2026-10-14T10:07:00+05:30', 'price': 10,
                        'detected_at': '2026-10-14T04:37:05+00:00', 'detail': {'stop': 8}}]}


def position():
    return {'tradingsymbol': 'SYNTHETIC_PE', 'exchange': 'NFO', 'instrument_token': 123,
            'opened_at': '2026-10-14T10:05:00+05:30', 'opened_at_basis': 'FIRST_FILL', 'avg_price': 9}


def test_entry_before_activation_is_explicit_and_uses_original_reference():
    result = execution_comparison(idea(), position())
    assert result['entry_timing'] == 'BEFORE_ACTIVATION'
    assert result['activation_delay_s'] == -120
    assert result['detection_delay_s'] == -125
    assert result['reference_entry'] == 10 and result['entry_price_delta'] == -1
    assert result['price_difference_basis'] == 'POSITION_AVERAGE_VS_ORIGINAL_SIGNAL_LEVEL'


def test_first_seen_is_not_an_execution_timestamp():
    p = position()
    p['opened_at_basis'] = 'FIRST_SEEN_BY_TRACKER'
    result = execution_comparison(idea(), p)
    assert result['entry_timing'] == 'UNKNOWN'
    assert result['activation_delay_s'] is None


def test_an_exact_name_with_a_different_token_is_not_comparable():
    p = position()
    p['instrument_token'] = 456
    assert execution_comparison(idea(), p)['state'] == 'CONTRACT_MISMATCH'


def test_missing_activation_does_not_use_detection_or_current_entry_as_fallback():
    i = idea()
    i['events'] = [{'type': 'IDEA', 'at': '2026-10-14T10:00:00+05:30', 'price': 10}]
    result = execution_comparison(i, position())
    assert result['entry_timing'] == 'UNKNOWN'
    assert result['reference_entry'] is None


def test_nonfinite_price_is_unknown():
    p = position()
    p['avg_price'] = float('nan')
    result = execution_comparison(idea(), p)
    assert result['entry_price_delta'] is None


def test_naive_execution_timestamp_is_unknown():
    p = position()
    p['opened_at'] = '2026-10-14T10:05:00'
    assert execution_comparison(idea(), p)['activation_delay_s'] is None
