import httpx
import pytest
from src.services import trade_journal as journal


def fill(identifier,side,quantity,price,time='2026-10-05 09:30:00'):
    return journal.project_fill({'trade_id':identifier,'order_id':'order','quantity':quantity,
        'average_price':price,'transaction_type':side,'tradingsymbol':'NIFTYCE',
        'exchange':'NFO','product':'MIS','fill_timestamp':time})


def test_fifo_partial_and_short_result_excludes_unmatched():
    pairs=journal.closed_pairs([fill('a','BUY',10,100),fill('b','SELL',4,120,'2026-10-05 09:35:00'),
        fill('c','SELL',10,90,'2026-10-05 09:40:00'),fill('d','BUY',2,80,'2026-10-05 09:45:00')])
    assert [row['gross_pnl'] for row in pairs]==[80,-60,20]
    assert all(row['costs'] is None for row in pairs)
    with pytest.raises(ValueError): fill('bad','BUY',1.5,100)
    with pytest.raises(ValueError): fill('bad','BUY',1,float('nan'))


def test_capture_idempotent_account_scoped_and_read_only(tmp_path,monkeypatch):
    monkeypatch.setattr(journal,'db_path',lambda:str(tmp_path/'journal.db'))
    monkeypatch.setattr(journal.kite_auth_service,'_read_env',lambda key:'fake')
    account=['first'];calls=[]
    raw={'trade_id':'a','order_id':'o','quantity':1,'average_price':100,'transaction_type':'BUY',
        'tradingsymbol':'NIFTYCE','exchange':'NFO','product':'MIS',
        'fill_timestamp':journal.datetime.now(journal.ZoneInfo('Asia/Kolkata')).isoformat()}
    def respond(request):
        calls.append(request.method)
        return httpx.Response(200,json={'status':'success','data':{'user_id':account[0]} if request.url.path=='/user/profile' else [raw] if account[0]=='first' else []})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert len(journal.capture(client)['items'])==1
        assert len(journal.capture(client)['items'])==1
        account[0]='second'
        assert journal.capture(client)['items']==[]
    assert set(calls)=={'GET'}


# ── T-406: order-book join (fixture bodies only; no real data) ──────────────────────────────────────────────────
ACCOUNT = 'f' * 64


def _fill(product='MIS', order_id='O1'):
    return {**fill('t1', 'SELL', 1, 100), 'order_id': order_id, 'product': product}


def test_normal_exit_is_your_order_and_raw_user_id_is_masked():
    order = {'placed_by': 'AB1234', 'tag': None, 'variety': 'regular', 'status': 'COMPLETE', 'status_message': None}
    out = journal.order_evidence(_fill(), order, 'AB1234', ACCOUNT)
    assert out['order_source'] == journal.ORDER_YOUR
    assert out['placed_by'] == out['user_id'] == journal.masked_user(ACCOUNT)
    assert 'AB1234' not in repr(out)


def test_documented_square_off_pattern_placed_by_not_account_on_mis():
    order = {'placed_by': 'RMSDEALER1', 'variety': 'regular', 'status': 'COMPLETE', 'tag': None}
    out = journal.order_evidence(_fill('MIS'), order, 'AB1234', ACCOUNT)
    assert out['order_source'] == journal.ORDER_BROKER_SQUARE_OFF and 'RMS' in out['order_source_basis']
    assert out['placed_by'] != out['user_id']
    assert journal.order_evidence(_fill('NRML'), order, 'AB1234', ACCOUNT)['order_source'] == journal.ORDER_BROKER_PLACED


def test_missing_field_or_order_is_unknown():
    assert journal.order_evidence(_fill(), {'variety': 'regular'}, 'AB1234', ACCOUNT)['order_source'] == journal.ORDER_UNKNOWN
    assert journal.order_evidence(_fill(), None, 'AB1234', ACCOUNT)['order_source'] == journal.ORDER_UNKNOWN
    assert journal.order_evidence(_fill(), {'placed_by': 'AB1234'}, None, ACCOUNT)['order_source'] == journal.ORDER_UNKNOWN
    assert journal.join_orders([_fill()], None, 'AB1234', ACCOUNT)[0]['order_source'] == journal.ORDER_UNKNOWN


def test_tracker_exit_source_reads_joined_fields():
    """The joined fields are the ones the Tracker's fills_basis.parse_fill / exit_source read (T-391.BE3)."""
    import sys, pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))
    from trade_tracker import fills_basis
    def leg_source(placed_by, product='MIS'):
        joined = journal.join_orders([_fill(product)], {'O1': {'placed_by': placed_by}}, 'AB1234', ACCOUNT)[0]
        parsed = fills_basis.parse_fill(joined)
        row = {**parsed, 'qty': 1, 'effect': 'CLOSE'}
        return fills_basis.exit_source([row], product)['source']
    assert leg_source('AB1234') == fills_basis.EXIT_YOUR_ORDER
    assert leg_source('RMSDEALER1') == fills_basis.EXIT_BROKER_MIS_SQUARE_OFF
    assert leg_source(None) == fills_basis.EXIT_UNKNOWN


def test_capture_joins_order_book_upgrades_stored_row_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, 'db_path', lambda: str(tmp_path / 'journal.db'))
    monkeypatch.setattr(journal.kite_auth_service, '_read_env', lambda key: 'fake')
    waits = []
    monkeypatch.setattr(journal, '_kite_wait', lambda family: waits.append(family))
    raw = {'trade_id': 'a', 'order_id': 'O1', 'quantity': 1, 'average_price': 100, 'transaction_type': 'SELL',
           'tradingsymbol': 'NIFTYCE', 'exchange': 'NFO', 'product': 'MIS',
           'fill_timestamp': journal.datetime.now(journal.ZoneInfo('Asia/Kolkata')).isoformat()}
    orders_up = [False]; calls = []
    def respond(request):
        calls.append((request.method, request.url.path))
        if request.url.path == '/user/profile':
            return httpx.Response(200, json={'status': 'success', 'data': {'user_id': 'AB1234'}})
        if request.url.path == '/orders':
            if not orders_up[0]:
                return httpx.Response(503, json={'status': 'error'})
            return httpx.Response(200, json={'status': 'success', 'data': [
                {'order_id': 'O1', 'placed_by': 'AB1234', 'variety': 'regular', 'status': 'COMPLETE'}]})
        return httpx.Response(200, json={'status': 'success', 'data': [raw]})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        first = journal.capture(client)
        assert first['status'] == 'AVAILABLE' and first['items'][0]['order_source'] == journal.ORDER_UNKNOWN
        orders_up[0] = True
        item = journal.capture(client)['items'][0]   # stored row without evidence gains it
        assert item['order_source'] == journal.ORDER_YOUR and item['placed_by'] == item['user_id']
        assert 'AB1234' not in repr(item)
        journal._order_books.clear()
        headers = {'Authorization': 'token x:y', 'X-Kite-Version': '3'}
        before = len(calls)
        journal.order_book(client, headers, 'k', {'O1'}); journal.order_book(client, headers, 'k', {'O1'})
        assert len(calls) - before == 1                       # cached within the TTL
        journal.order_book(client, headers, 'k', {'O2'})      # an order missing from the cache forces a re-read
        assert len(calls) - before == 2
        journal._order_books.clear()
    assert {m for m, _ in calls} == {'GET'} and set(waits) == {'other'}
