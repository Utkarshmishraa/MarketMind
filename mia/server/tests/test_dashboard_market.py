from datetime import datetime, timezone
import httpx
from src.services.market_data import dashboard_market as market


def test_indices_and_members_do_not_use_orchestrator(monkeypatch):
    market._cache.clear();monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
    def source(request):
        if request.url.host=='127.0.0.1':
            assert request.url.path=='/api/market/instruments/NSE'
            assert 'authorization' not in request.headers
            return httpx.Response(200,json={'exchange':'NSE','provider':'KITE','mode':'MONITOR_ONLY','instruments':[
                {'instrument_token':'1','tradingsymbol':'NIFTY NEXT 50','name':'','segment':'INDICES'},
                {'instrument_token':'2','tradingsymbol':'NIFTY MIDCAP 150','name':'','segment':'INDICES'},
                {'instrument_token':'3','tradingsymbol':'RELIANCE','name':'Reliance','segment':'NSE'}]})
        assert request.url.path.endswith('ind_niftynext50list.csv')
        return httpx.Response(200,text='Company Name,Industry,Symbol\nExample,Finance,EXAMPLE\n')
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        assert len(market.catalogue(client)['indices'])==2
        assert market.members('NIFTY NEXT 50',client)['members'][0]['provider_symbol']=='NSE:EXAMPLE'
        assert market.members('UNKNOWN INDEX',client)['status']=='UNSUPPORTED'


def test_quote_timestamp_and_missing_are_not_fabricated(monkeypatch):
    monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
    def source(request):
        assert request.url.host=='127.0.0.1' and request.url.path=='/api/market/quotes'
        assert 'authorization' not in request.headers
        return httpx.Response(200,json={'provider':'KITE','mode':'MONITOR_ONLY','quotes':{'NSE:EXAMPLE':{'last_price':105,'ohlc':{'close':100},'timestamp':datetime.now(timezone.utc).isoformat()}}})
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        rows=market.quotes(['NSE:EXAMPLE','NSE:MISSING'],client)['quotes']
        assert rows[0]['status']=='VALID' and rows[0]['change_pct']==5
        assert rows[0]['open'] is None   # no open in the quote: never invented
        assert rows[1]=={'instrument':'NSE:MISSING','status':'MISSING'}


def test_t835_quotes_return_the_day_open_for_movers_vs_open(monkeypatch):
    monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
    stamp=datetime.now(timezone.utc).isoformat()
    def source(request):
        return httpx.Response(200,json={'provider':'KITE','mode':'MONITOR_ONLY','quotes':{
            'NSE:A':{'last_price':105,'ohlc':{'open':102,'close':100},'timestamp':stamp},
            'NSE:B':{'last_price':50,'ohlc':{'open':0,'close':49},'timestamp':stamp}}})
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        rows=market.quotes(['NSE:A','NSE:B'],client)['quotes']
    assert rows[0]['open']==102.0 and rows[1]['open'] is None   # a zero open is not an open


def test_kite_index_spellings_resolve_and_unverified_indices_are_flagged(monkeypatch):
    market._cache.clear();monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
    assert market.membership_file('NIFTY SMLCAP 100')=='ind_niftysmallcap100list.csv'
    assert market.membership_file('NIFTY TOTAL MKT')=='ind_niftytotalmarket_list.csv'
    assert market.membership_file('NIFTY BANK')=='ind_niftybanklist.csv'
    assert market.membership_file('NIFTY MID SELECT') is None
    rows={'exchange':'NSE','provider':'KITE','instruments':[
        {'instrument_token':'1','tradingsymbol':'NIFTY BANK','name':'','segment':'INDICES'},
        {'instrument_token':'2','tradingsymbol':'NIFTY MID SELECT','name':'','segment':'INDICES'},
        {'instrument_token':'3','tradingsymbol':'INDIA VIX','name':'','segment':'INDICES'}]}
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200,json=rows))) as client:
        flags={r['symbol']:r['has_members'] for r in market.catalogue(client)['indices']}
    assert flags=={'NIFTY BANK':True,'NIFTY MID SELECT':False,'INDIA VIX':False}
