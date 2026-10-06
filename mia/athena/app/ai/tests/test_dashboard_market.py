from datetime import datetime, timezone
import httpx
from src.services.market_data import dashboard_market as market


def test_indices_and_members_do_not_use_orchestrator(monkeypatch):
    market._cache.clear();monkeypatch.setattr(market,'headers',lambda:{})
    def source(request):
        assert request.url.host != '127.0.0.1'
        if request.url.host=='api.kite.trade':
            return httpx.Response(200,text='instrument_token,tradingsymbol,name,segment\n1,NIFTY NEXT 50,,INDICES\n2,NIFTY MIDCAP 150,,INDICES\n3,RELIANCE,Reliance,NSE\n')
        assert request.url.path.endswith('ind_niftynext50list.csv')
        return httpx.Response(200,text='Company Name,Industry,Symbol\nExample,Finance,EXAMPLE\n')
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        assert len(market.catalogue(client)['indices'])==2
        assert market.members('NIFTY NEXT 50',client)['members'][0]['provider_symbol']=='NSE:EXAMPLE'
        assert market.members('UNKNOWN INDEX',client)['status']=='UNSUPPORTED'


def test_quote_timestamp_and_missing_are_not_fabricated(monkeypatch):
    monkeypatch.setattr(market,'headers',lambda:{})
    def source(request):
        return httpx.Response(200,json={'status':'success','data':{'NSE:EXAMPLE':{'last_price':105,'ohlc':{'close':100},'timestamp':datetime.now(timezone.utc).isoformat()}}})
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        rows=market.quotes(['NSE:EXAMPLE','NSE:MISSING'],client)['quotes']
        assert rows[0]['status']=='VALID' and rows[0]['change_pct']==5
        assert rows[1]=={'instrument':'NSE:MISSING','status':'MISSING'}


def test_kite_index_spellings_resolve_and_unverified_indices_are_flagged(monkeypatch):
    market._cache.clear();monkeypatch.setattr(market,'headers',lambda:{})
    assert market.membership_file('NIFTY SMLCAP 100')=='ind_niftysmallcap100list.csv'
    assert market.membership_file('NIFTY TOTAL MKT')=='ind_niftytotalmarket_list.csv'
    assert market.membership_file('NIFTY BANK')=='ind_niftybanklist.csv'
    assert market.membership_file('NIFTY MID SELECT') is None
    rows='instrument_token,tradingsymbol,name,segment\n1,NIFTY BANK,,INDICES\n2,NIFTY MID SELECT,,INDICES\n3,INDIA VIX,,INDICES\n'
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200,text=rows))) as client:
        flags={r['symbol']:r['has_members'] for r in market.catalogue(client)['indices']}
    assert flags=={'NIFTY BANK':True,'NIFTY MID SELECT':False,'INDIA VIX':False}
