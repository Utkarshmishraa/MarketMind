"""Compare personal fills with immutable signal facts, without inferring influence."""
from datetime import datetime
from math import isfinite


def _time(value):
    try:
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result if result.tzinfo is not None and result.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def _price(value):
    try:
        result = float(value)
        return result if isfinite(result) and result > 0 else None
    except (ValueError, TypeError):
        return None


def execution_comparison(idea, position):
    result = dict(state='UNAVAILABLE', entry_timing='UNKNOWN', activation_delay_s=None,
                  detection_delay_s=None, reference_entry=None, entry_price_delta=None,
                  price_difference_basis='POSITION_AVERAGE_VS_ORIGINAL_SIGNAL_LEVEL')
    if not idea:
        return result
    contract = idea.get('contract') or {}
    if (not contract.get('tradingsymbol') or not contract.get('exchange') or
            any(contract.get(k) != position.get(k) for k in ('tradingsymbol', 'exchange')) or
            (contract.get('instrument_token') is not None and position.get('instrument_token') is not None
             and contract['instrument_token'] != position['instrument_token'])):
        result['state'] = 'CONTRACT_MISMATCH'
        return result
    events = [(event, _time(event.get('at'))) for event in idea.get('events', [])
              if event.get('type') in {'ACTIVATED', 'NEW_IDEA'} and not event.get('void')]
    events = [(event, at) for event, at in events if at is not None]
    if not events:
        return result
    event, activation = min(events, key=lambda pair: pair[1])
    result['state'] = 'SIGNAL_REFERENCE'
    result['reference_entry'] = _price(event.get('price'))
    average = _price(position.get('avg_price'))
    if average is not None and result['reference_entry'] is not None:
        result['entry_price_delta'] = average - result['reference_entry']
    opened = _time(position.get('opened_at')) if position.get('opened_at_basis') == 'FIRST_FILL' else None
    if opened is not None:
        delay = (opened - activation).total_seconds()
        result['activation_delay_s'] = delay
        result['entry_timing'] = 'BEFORE_ACTIVATION' if delay < 0 else 'AT_ACTIVATION' if delay == 0 else 'AFTER_ACTIVATION'
        detected = _time(event.get('detected_at'))
        if detected is not None:
            result['detection_delay_s'] = (opened - detected).total_seconds()
    return result
