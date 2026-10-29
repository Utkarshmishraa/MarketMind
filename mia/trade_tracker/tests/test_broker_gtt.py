"""Synthetic broker exit triggers; no live broker calls."""
from copy import deepcopy
from trade_tracker.personal_trades import broker_gtt_for
from trade_tracker.personal_rules import stop_in_force


def fixture():
    position = dict(exchange='NFO', tradingsymbol='SYNTHETIC_CE', instrument_token=123, product='NRML', quantity=2)
    item = dict(position, id=1, status='active', type='two-leg', legs=[
        dict(position, transaction_type='SELL', trigger=8, price=7.9),
        dict(position, transaction_type='SELL', trigger=12, price=11.9)])
    return position, dict(status='AVAILABLE', as_of='2026-10-14T04:35:00+00:00', items=[item])


def test_gtt_stop_and_target_preserve_trigger_limit_and_quantity():
    p, s = fixture()
    before = deepcopy(p)
    out = broker_gtt_for(p, s)
    assert [t['label'] for t in out['triggers']] == ['STOP_TRIGGER', 'TARGET_TRIGGER']
    assert out['triggers'][0]['trigger'] == 8 and out['triggers'][0]['price'] == 7.9
    assert p == before  # never overwrite rule levels or historical risk


def test_inactive_wrong_token_product_and_entry_orders_do_not_protect_position():
    for change in ('inactive', 'token', 'product', 'entry'):
        p, s = fixture()
        item = s['items'][0]
        if change == 'inactive': item['status'] = 'triggered'
        if change == 'token': item['instrument_token'] = 456
        if change == 'product':
            for leg in item['legs']: leg['product'] = 'MIS'
        if change == 'entry':
            for leg in item['legs']: leg['transaction_type'] = 'BUY'
        assert broker_gtt_for(p, s)['status'] == 'NO_MATCHING_ACTIVE_EXIT'


def test_failed_read_is_unknown_and_partial_quantity_is_explicit():
    p, s = fixture()
    assert broker_gtt_for(p, dict(status='UNAVAILABLE'))['status'] == 'UNAVAILABLE'
    s['items'][0]['legs'][0]['quantity'] = 1
    assert broker_gtt_for(p, s)['triggers'][0]['covers_position'] is False


def test_short_position_uses_upper_stop_trigger_and_lower_target():
    p, s = fixture()
    p['quantity'] = -2
    for leg in s['items'][0]['legs']: leg['transaction_type'] = 'BUY'
    out = broker_gtt_for(p, s)
    assert [(t['label'], t['trigger']) for t in out['triggers']] == [('STOP_TRIGGER', 12), ('TARGET_TRIGGER', 8)]


def test_separate_single_exit_gtts_are_classified_against_known_position_average():
    p, s = fixture()
    p['average_price'] = 10
    s['items'] = [dict(s['items'][0], id=index, type='single', legs=[leg])
                  for index, leg in enumerate(s['items'][0]['legs'])]
    out = broker_gtt_for(p, s)
    assert [t['label'] for t in out['triggers']] == ['STOP_TRIGGER', 'TARGET_TRIGGER']
    force = stop_in_force(dict(side='BUY', broker_gtt=out))   # T-2003: the GTT trigger the owner set
    assert (force['stop'], force['source']) == (8, 'BROKER_GTT')


def test_partial_broker_stop_cannot_define_full_position_risk():
    p, s = fixture()
    s['items'][0]['legs'][0]['quantity'] = 1
    assert stop_in_force(dict(side='BUY', broker_gtt=broker_gtt_for(p, s)))['stop'] is None
