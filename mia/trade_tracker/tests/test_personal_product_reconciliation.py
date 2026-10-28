"""Synthetic MIS-to-NRML conversion; original executions remain immutable."""
from copy import deepcopy
from datetime import datetime, timezone
from trade_tracker.personal_trades import PersonalTracker
from trade_tracker.storage import TradeRepository
from trade_tracker import fills_basis


NOW = datetime(2026, 10, 14, 6, 0, tzinfo=timezone.utc)
SESSION = '2026-10-14'   # the broker day of the read (T-2158: PersonalTracker._read_day)


def fixture(tmp_path):
    tracker = PersonalTracker(TradeRepository(tmp_path / 'tracker.sqlite3'))
    fill = dict(trade_id='synthetic-1', order_id='order-1', symbol='SYNTHETIC_CE', exchange='NFO',
                product='MIS', side='BUY', quantity=2, price=10, at='2026-10-14T04:00:00+00:00')
    source = dict(tradingsymbol='SYNTHETIC_CE', exchange='NFO', product='MIS', quantity=0, overnight_quantity=0)
    target = dict(source, product='NRML', quantity=2, average_price=10)
    return tracker, dict(net=[source, target]), [fill]


def test_unique_open_execution_leg_reconciles_to_current_product_without_rewriting_fill(tmp_path):
    tracker, body, fills = fixture(tmp_path)
    original = deepcopy(fills)
    legs = tracker._legs(body, fills, NOW, SESSION)
    target = legs['NFO|SYNTHETIC_CE|NRML'][-1]
    assert target['open_quantity'] == 2 and target['open_avg'] == 10
    assert target['product_reconciliation']['from_product'] == 'MIS'
    assert target['product_reconciliation']['basis'] == 'BROKER_NET_POSITION_AND_EXECUTED_FILLS'
    assert fills == original


def test_ambiguous_target_fills_or_quantity_mismatch_are_not_reconciled(tmp_path):
    tracker, body, fills = fixture(tmp_path)
    body['net'][1]['quantity'] = 3
    assert 'NFO|SYNTHETIC_CE|NRML' not in tracker._legs(body, fills, NOW, SESSION)
    body['net'][1]['quantity'] = 2
    fills.append(dict(fills[0], trade_id='synthetic-2', product='NRML', side='SELL', quantity=1))
    assert 'NFO|SYNTHETIC_CE|NRML' not in tracker._legs(body, fills, NOW, SESSION)


def test_prior_closed_source_legs_are_kept_in_the_execution_product(tmp_path):
    tracker, body, fills = fixture(tmp_path)
    fills = [dict(fills[0], trade_id='old-buy', at='2026-10-14T03:50:00+00:00'),
             dict(fills[0], trade_id='old-sell', side='SELL', price=11, at='2026-10-14T03:55:00+00:00'), fills[0]]
    legs = tracker._legs(body, fills, NOW, SESSION)
    assert legs['NFO|SYNTHETIC_CE|MIS'][0]['status'] == 'CLOSED'
    assert legs['NFO|SYNTHETIC_CE|NRML'][-1]['status'] == 'OPEN'


def test_converted_position_closed_in_new_product_uses_both_original_executions(tmp_path):
    tracker, body, fills = fixture(tmp_path)
    body['net'][1]['quantity'] = 0
    fills.append(dict(fills[0], trade_id='exit', product='NRML', side='SELL', price=12,
                      at='2026-10-14T05:00:00+00:00'))
    original = deepcopy(fills)
    leg = tracker._legs(body, fills, NOW, SESSION)['NFO|SYNTHETIC_CE|NRML'][-1]
    assert leg['status'] == 'CLOSED' and leg['closed_qty'] == 2
    assert leg['entry_avg'] == 10 and leg['exit_avg'] == 12
    assert fills == original


def test_poll_based_conversion_closes_are_audited_and_not_counted_twice(tmp_path):
    tracker, body, fills = fixture(tmp_path)
    tracker.initialize()
    body['net'][1]['quantity'] = 0
    fills.append(dict(fills[0], trade_id='exit', product='NRML', side='SELL', price=12, at='2026-10-14T05:00:00+00:00'))
    legs = tracker._legs(body, fills, NOW, SESSION)
    common = dict(status='CLOSED', pnl_basis='UNKNOWN_NO_FILLS', side='BUY', quantity=2,
                  avg_price=10, lot_size=1, carried=False, session_date='2026-10-14')
    records = [dict(common, id='source', position_key='NFO|SYNTHETIC_CE|MIS', leg_no=1,
                    first_seen='2026-10-14T04:00:01+00:00', closed_at='2026-10-14T04:10:00+00:00'),
               dict(common, id='target', position_key='NFO|SYNTHETIC_CE|NRML', leg_no=None,
                    first_seen='2026-10-14T04:10:00+00:00', closed_at='2026-10-14T05:00:05+00:00'),
               dict(common, id='duplicate', position_key='NFO|SYNTHETIC_CE|NRML', leg_no=None,
                    first_seen='2026-10-14T04:15:00+00:00', closed_at='2026-10-14T04:30:00+00:00')]
    tracker._reconcile_observed_records(records, legs, NOW)
    assert [p['status'] for p in records] == ['SUPERSEDED', 'CLOSED', 'SUPERSEDED']
    assert records[1]['pnl_basis'] == fills_basis.BASIS and records[1]['realised'] == 4
    assert all(p['repair_history'][0]['previous']['status'] == 'CLOSED' for p in records)


def test_an_earlier_unverified_close_is_not_replaced_by_a_later_trade(tmp_path):
    tracker, body, fills = fixture(tmp_path)
    tracker.initialize()
    legs = tracker._legs(body, fills, NOW, SESSION)
    pos = dict(id='earlier', position_key='NFO|SYNTHETIC_CE|NRML', status='CLOSED',
               pnl_basis='UNKNOWN_NO_FILLS', side='BUY', quantity=2, avg_price=10, carried=False,
               first_seen='2026-10-14T03:00:00+00:00', closed_at='2026-10-14T03:30:00+00:00')
    original = deepcopy(pos)
    tracker._reconcile_observed_records([pos], legs, NOW)
    assert pos == original
