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
