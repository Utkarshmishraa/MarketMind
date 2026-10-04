"""T-126: Insight option evidence for BANKNIFTY and stock options passes/fails with the same rules as NIFTY.
SIMULATED payloads shaped like the Kite-backed Insight option chain; Kite facts shaped like /api/instruments."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator.insight_options import option_metrics
from orchestrator.instruments import parse_contract_facts

NOW = datetime(2026, 10, 5, 5, tzinfo=timezone.utc)   # 10:30 IST
CASES = {  # symbol: (ATM strike, strike step, lot, nearest expiry, next expiry)
    'NIFTY': (25000, 50, 65, '2026-10-06', '2026-10-13'),
    'BANKNIFTY': (56000, 100, 35, '2026-10-28', '2026-11-25'),
    'RELIANCE': (1370, 10, 500, '2026-10-28', '2026-11-25'),
}


def chain(symbol, window=2, expiry=None):
    atm, step, lot, nearest, _next = CASES[symbol]
    expiry = expiry or nearest
    rows = [{'strikePrice': atm + k * step, 'expiryDate': expiry,
             'CE': {'openInterest': 1000 + k, 'totalTradedVolume': 500, 'lastPrice': 120.5,
                    'bidprice': 120.0, 'askPrice': 121.0},
             'PE': {'openInterest': 900, 'totalTradedVolume': 400, 'lastPrice': 98.0}}
            for k in range(-window, window + 1)]
    return {'symbol': symbol, 'source': 'KITE_LIVE', 'timestamp': NOW.isoformat(), 'expiry': expiry,
            'strike_step': step, 'lot_size': lot, 'strikes': rows}


def facts(symbol, **overrides):
    atm, step, lot, nearest, nxt = CASES[symbol]
    body = {'symbol': symbol, 'source': 'KITE', 'fetched_at': (NOW - timedelta(hours=1)).isoformat(),
            'lot_size': lot, 'strike_step': step, 'tick_size': 0.05, 'expiries': [nearest, nxt],
            'nearest_expiry': nearest, 'config_mismatch': {}, **overrides}
    return parse_contract_facts(symbol, body, loaded_at=NOW - timedelta(hours=1))


def check(symbol, payload=None, strike=None, **kwargs):
    kwargs.setdefault('contract_facts', facts(symbol))
    kwargs.setdefault('atm_window', 2)
    return option_metrics(payload or chain(symbol), CASES[symbol][0] if strike is None else strike, 'CE',
                          symbol=symbol, now=NOW, **kwargs)


SYMBOLS = list(CASES)


@pytest.mark.parametrize('symbol', SYMBOLS)
def test_valid_chain_passes_for_every_symbol(symbol):
    result = check(symbol)
    assert result['symbol'] == symbol and result['expiry'] == CASES[symbol][3]
    assert result['open_interest'] == 1000 and result['premium'] == 120.5 and result['bid_ask_spread_pct'] > 0
    assert check(symbol, contract_facts=facts(symbol).to_dict())['symbol'] == symbol   # dict form too


@pytest.mark.parametrize('symbol', SYMBOLS)
def test_symbol_must_match_request_and_facts(symbol):
    other = next(s for s in SYMBOLS if s != symbol)
    with pytest.raises(ValueError, match='symbol does not match'):
        check(symbol, payload=chain(other))
    with pytest.raises(ValueError, match='not for'):
        check(symbol, contract_facts=facts(other))


@pytest.mark.parametrize('symbol', SYMBOLS)
@pytest.mark.parametrize('field,value', [('source', 'KITE_CLOSED'), ('source', 'SIMULATED'), ('timestamp', None),
    ('timestamp', '2026-10-05T05:00:00'), ('timestamp', (NOW - timedelta(seconds=61)).isoformat())])
def test_stale_or_unverified_feed_rejected_for_every_symbol(symbol, field, value):
    payload = chain(symbol)
    payload[field] = value
    with pytest.raises(ValueError):
        check(symbol, payload=payload)


@pytest.mark.parametrize('symbol', SYMBOLS)
def test_expiry_must_be_the_kite_nearest_expiry(symbol):
    later = CASES[symbol][4]
    with pytest.raises(ValueError, match='Kite contract expiry'):
        check(symbol, payload=chain(symbol, expiry=later))
    assert check(symbol, payload=chain(symbol, expiry=later), expected_expiry=later)['expiry'] == later
    with pytest.raises(ValueError, match='Kite contract expiry'):
        check(symbol, payload=chain(symbol, expiry='2026-12-31'), expected_expiry='2026-12-31')
    with pytest.raises(ValueError, match='expected contract expiry'):
        check(symbol, expected_expiry=later)


@pytest.mark.parametrize('symbol', SYMBOLS)
def test_atm_window_must_be_complete(symbol):
    payload = chain(symbol)
    del payload['strikes'][0]                         # ATM-2 missing
    with pytest.raises(ValueError, match='missing strike'):
        check(symbol, payload=payload)
    assert check(symbol, payload=payload, atm_window=1)['symbol'] == symbol
    payload = chain(symbol)
    del payload['strikes'][-1]['PE']                  # ATM+2 has one side only
    with pytest.raises(ValueError, match='missing strike'):
        check(symbol, payload=payload)
    payload = chain(symbol)
    payload['strikes'].append(deepcopy(payload['strikes'][1]))   # duplicate ATM-1
    with pytest.raises(ValueError, match='missing strike'):
        check(symbol, payload=payload)


@pytest.mark.parametrize('symbol', SYMBOLS)
def test_strike_and_contract_facts_must_agree_with_kite(symbol):
    atm, step, lot, *_ = CASES[symbol]
    with pytest.raises(ValueError, match='strike grid'):
        check(symbol, strike=atm + step / 2)
    for key, value in (('strike_step', step * 2), ('lot_size', lot + 1)):
        payload = chain(symbol)
        payload[key] = value
        with pytest.raises(ValueError, match=key):
            check(symbol, payload=payload)
    with pytest.raises(ValueError, match=key):
        check(symbol, contract_facts=facts(symbol, lot_size=[lot, lot * 2]))


@pytest.mark.parametrize('symbol', SYMBOLS)
def test_requested_strike_must_exist_exactly_once(symbol):
    atm, step, *_ = CASES[symbol]
    with pytest.raises(ValueError, match='exactly one'):
        check(symbol, strike=atm + 10 * step, atm_window=0)


@pytest.mark.parametrize('symbol', SYMBOLS)
def test_missing_quotes_stay_missing_not_guessed(symbol):
    payload = chain(symbol)
    atm_row = payload['strikes'][2]
    atm_row['CE'].pop('lastPrice')
    atm_row['CE']['askPrice'] = 0
    result = check(symbol, payload=payload)
    assert result['premium'] is None and result['ask'] is None and result['bid_ask_spread_pct'] is None
    atm_row['CE']['openInterest'] = None
    with pytest.raises(ValueError, match='OI and volume'):
        check(symbol, payload=payload)


def test_atm_window_without_any_step_fails_closed():
    payload = chain('BANKNIFTY')
    payload.pop('strike_step')
    with pytest.raises(ValueError, match='Strike step is unknown'):
        option_metrics(payload, 56000, 'CE', symbol='BANKNIFTY', now=NOW, atm_window=1)
    assert option_metrics(payload, 56000, 'CE', symbol='BANKNIFTY', now=NOW)['symbol'] == 'BANKNIFTY'


@pytest.mark.parametrize('symbol', ['', 'nifty', 'NIFTY 50', None, 'A' * 40])
def test_invalid_requested_symbol(symbol):
    with pytest.raises(ValueError):
        option_metrics(chain('NIFTY'), 25000, 'CE', symbol=symbol, now=NOW)


def test_default_symbol_is_still_nifty():
    assert option_metrics(chain('NIFTY'), 25000, 'CE', now=NOW)['symbol'] == 'NIFTY'
    with pytest.raises(ValueError, match='does not match NIFTY'):
        option_metrics(chain('BANKNIFTY'), 56000, 'CE', now=NOW)
