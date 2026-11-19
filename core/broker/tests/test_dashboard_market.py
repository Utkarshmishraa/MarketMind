from datetime import datetime, timezone
import httpx
from src.services.market_data import dashboard_market as market


def test_indices_and_members_do_not_use_orchestrator(monkeypatch,tmp_path):
    market._cache.clear();market._member_failures.clear();monkeypatch.setattr(market,'_members_dir',lambda:tmp_path)
    monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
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
        assert len([r for r in market.catalogue(client)['indices'] if r.get('exchange')!='BSE'])==2   # T-4008: plus the BSE rows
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
    assert market.membership_file('NIFTY MID SELECT')=='ind_niftymidcapselect_list.csv'   # T-4007 (was: no list)
    assert market.membership_file('NIFTY MICROCAP250') is None
    rows={'exchange':'NSE','provider':'KITE','instruments':[
        {'instrument_token':'1','tradingsymbol':'NIFTY BANK','name':'','segment':'INDICES'},
        {'instrument_token':'2','tradingsymbol':'NIFTY MICROCAP250','name':'','segment':'INDICES'},
        {'instrument_token':'3','tradingsymbol':'INDIA VIX','name':'','segment':'INDICES'}]}
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200,json=rows))) as client:
        flags={r['symbol']:r['has_members'] for r in market.catalogue(client)['indices'] if r.get('exchange')!='BSE'}   # T-4008: the BSE rows have their own test
    assert flags=={'NIFTY BANK':True,'NIFTY MICROCAP250':False,'INDIA VIX':False}


def test_t1328_pending_quotes_are_pending_and_a_failed_batch_is_served_from_held_rows(monkeypatch):
    """T-1328 (live 22 Oct: an index switch answered 503 and the map stuck on 'Loading'): an instrument the market-data
    service is still fetching is PENDING (the page asks again), and a batch it cannot answer is a 200 with the held rows
    (re-aged) plus the service's reason, never a 503. Fails on the old code: MISSING, then an exception (the 503)."""
    market._HELD.clear();monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
    stamp=datetime.now(timezone.utc).isoformat()
    def first(request):
        return httpx.Response(200,json={'provider':'KITE','quotes':{'NSE:A':{'last_price':105,'ohlc':{'close':100},'timestamp':stamp}},
                                        'pending':['NSE:B']})
    with httpx.Client(transport=httpx.MockTransport(first)) as client:
        rows=market.quotes(['NSE:A','NSE:B','NSE:C'],client)['quotes']
    assert [r['status'] for r in rows]==['VALID','PENDING','MISSING']
    def limited(request):
        return httpx.Response(503,json={'detail':'Kite quote budget busy','status':'RATE_LIMITED','provider':'KITE'})
    with httpx.Client(transport=httpx.MockTransport(limited)) as client:
        body=market.quotes(['NSE:A','NSE:B'],client)
    assert body['error']=='Kite quote budget busy (HTTP 503)'
    assert body['quotes'][0]['last_price']==105 and body['quotes'][0]['status']=='VALID'
    assert body['quotes'][1]=={'instrument':'NSE:B','status':'PENDING'}
    # a held row older than 60 s is never shown as fresh
    held_at,row=market._HELD['NSE:A'];market._HELD['NSE:A']=(held_at,{**row,'timestamp':'2026-01-01T00:00:00+00:00'})
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200,text='not json'))) as client:
        body=market.quotes(['NSE:A'],client)
    assert body['quotes'][0]['status']=='STALE' and body['error']


def test_t1328_dashboard_quotes_route_answers_200_when_the_market_data_service_is_down(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.controllers import broker_controller
    app=FastAPI();app.include_router(broker_controller.router)
    market._HELD.clear();monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:1')
    monkeypatch.setattr(market,'members',lambda symbol:{'members':[{'symbol':'A','provider_symbol':'NSE:A'}],'status':'AVAILABLE','source':'x'})
    response=TestClient(app).get('/kite/dashboard/universe',params={'symbol':'NIFTY 50'})   # T-3268: the map's one read
    assert response.status_code==200
    batch,=response.json()['quote_batches']
    assert batch['quotes']==[{'instrument':'NSE:A','status':'PENDING'}] and batch['error']


# -- T-2880 (live 5 Nov 10:13: /kite/dashboard/quotes 801 ms p95 against 500 ms: every read waited for market-data) ----
def _counting_source(calls, price=105):
    stamp=datetime.now(timezone.utc).isoformat()
    def source(request):
        calls.append(request.url.path)
        return httpx.Response(200,json={'provider':'KITE','mode':'MONITOR_ONLY','quotes':{
            'NSE:A':{'last_price':price+len(calls),'ohlc':{'close':100},'timestamp':stamp}}})
    return source


def test_t2880_a_batch_answered_seconds_ago_is_served_without_asking_market_data_again(monkeypatch):
    monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
    calls,clock=[],[1000.0];monkeypatch.setattr(market.time,'monotonic',lambda:clock[0])
    with httpx.Client(transport=httpx.MockTransport(_counting_source(calls))) as client:
        first=market.quotes(['NSE:A'],client)
        clock[0]+=market.QUOTES_FRESH_S-0.1
        again=market.quotes(['NSE:A'],client)
    assert calls==['/api/market/quotes'] and again['quotes']==first['quotes']
    assert again['answered_at']==first['answered_at'] and again['answer_age_s']==round(market.QUOTES_FRESH_S-0.1,1)


def test_t2880_an_older_batch_is_served_at_once_while_one_background_read_replaces_it(monkeypatch):
    """Old: every read called market-data and waited for its answer (and, behind it, for Kite REST)."""
    monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
    monkeypatch.setattr(market,'_quotes_stale_s',lambda:market.QUOTES_STALE_S)   # in the watched hours
    calls,started,clock=[],[],[1000.0]
    monkeypatch.setattr(market.time,'monotonic',lambda:clock[0]);monkeypatch.setattr(market,'_spawn',started.append)
    source=_counting_source(calls)
    monkeypatch.setattr(market.httpx,'Client',lambda **kw:_REAL_CLIENT(transport=httpx.MockTransport(source)))
    first=market.quotes(['NSE:A'])
    clock[0]+=10
    served=[market.quotes(['NSE:A']) for _ in range(3)]
    assert len(calls)==1 and all(s['quotes']==first['quotes'] for s in served)   # no wait; the row re-aged by its own time
    assert all(s['answered_at']==first['answered_at'] and s['answer_age_s']==10.0 for s in served)
    assert len(started)==1                                                       # ONE refresh, not one per reader
    started[0]()
    assert len(calls)==2 and market.quotes(['NSE:A'])['quotes'][0]['last_price']==107
    clock[0]+=market.QUOTES_STALE_S+1                                            # past the window: this read waits
    market.quotes(['NSE:A'])
    assert len(calls)==3 and len(started)==1


def test_t2880_a_failed_background_read_keeps_the_answer_and_is_tried_again(monkeypatch):
    monkeypatch.setattr(market,'_marketdata_base_url',lambda:'http://127.0.0.1:8004')
    monkeypatch.setattr(market,'_quotes_stale_s',lambda:float('inf'))           # off-market: no age limit
    started,clock=[],[0.0]
    monkeypatch.setattr(market.time,'monotonic',lambda:clock[0]);monkeypatch.setattr(market,'_spawn',started.append)
    with httpx.Client(transport=httpx.MockTransport(_counting_source([]))) as client:
        first=market.quotes(['NSE:A'],client)
    monkeypatch.setattr(market.httpx,'Client',lambda **kw:_REAL_CLIENT(transport=httpx.MockTransport(
        lambda r:httpx.Response(503,json={'detail':'busy'}))))
    clock[0]+=3600
    assert market.quotes(['NSE:A'])['quotes']==first['quotes']
    started[0]()
    assert market.quotes(['NSE:A'])['quotes']==first['quotes'] and len(started)==2


_REAL_CLIENT=httpx.Client
