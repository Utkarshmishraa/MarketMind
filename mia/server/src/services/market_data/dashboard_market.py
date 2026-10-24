"""Dashboard-owned index catalogue, membership and read-only market quotes."""
import csv
import io
import math
import os
import re
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import httpx

_cache={}; _lock=threading.Lock()
MEMBERSHIP={
    'NIFTY50':'ind_nifty50list.csv', 'NIFTYNEXT50':'ind_niftynext50list.csv',
    'NIFTY100':'ind_nifty100list.csv', 'NIFTY200':'ind_nifty200list.csv',
    'NIFTY500':'ind_nifty500list.csv', 'NIFTYMIDCAP50':'ind_niftymidcap50list.csv',
    'NIFTYMIDCAP100':'ind_niftymidcap100list.csv', 'NIFTYMIDCAP150':'ind_niftymidcap150list.csv',
    'NIFTYSMALLCAP100':'ind_niftysmallcap100list.csv', 'NIFTYBANK':'ind_niftybanklist.csv',
    'NIFTYIT':'ind_niftyitlist.csv', 'NIFTYFINSERVICE':'ind_niftyfinancelist.csv',
    # Official niftyindices.com files already used by replay_lab (nifty_total_market) and the selection universe.
    'NIFTYSMALLCAP250':'ind_niftysmallcap250list.csv', 'NIFTYTOTALMARKET':'ind_niftytotalmarket_list.csv',
}
# Kite's instrument list spells some indices differently from niftyindices.com ("NIFTY SMLCAP 100", "NIFTY TOTAL MKT").
_KITE_SPELLINGS=(('SMLCAP','SMALLCAP'),('TOTALMKT','TOTALMARKET'))


def _marketdata_base_url():
    return os.getenv('INSIGHT_DATA_BASE_URL', 'http://127.0.0.1:8004').rstrip('/')


def membership_file(symbol):
    """Official constituent file for an index named as Kite names it (tradingsymbol), or None when no verified list exists."""
    normalized=re.sub('[^A-Z0-9]','',str(symbol or '').upper())
    for kite,official in _KITE_SPELLINGS:normalized=normalized.replace(kite,official)
    return MEMBERSHIP.get(normalized)


def catalogue(client=None):
    """NSE index catalogue from today's Kite instrument list (T-963: the one per-IST-day list in broker_positions;
    as_of is that list's fetch time, not this call's)."""
    from src.services import broker_positions
    listing=broker_positions.instrument_catalogue('NSE',client=client)
    with _lock:
        cached=_cache.get('catalogue')
        if cached and cached[0] is listing:return cached[1]
    rows=[{'instrument_token':int(row['instrument_token']),'provider_symbol':f"NSE:{row['tradingsymbol']}",
        'symbol':row['tradingsymbol'],'display_name':row.get('name') or row['tradingsymbol'],
        'has_members':membership_file(row['tradingsymbol']) is not None}
        for row in listing['rows'] if row.get('segment')=='INDICES']
    if not rows: raise ValueError('No provider index catalogue')
    result={'indices':rows,'as_of':listing['as_of'],'ist_day':listing['ist_day'],'source':'KITE_INSTRUMENTS','mode':'MONITOR_ONLY'}
    with _lock:_cache['catalogue']=(listing,result)
    return result


def members(symbol,client=None):
    filename=membership_file(symbol)
    if not filename: return {'members':[],'status':'UNSUPPORTED','source':None}
    with _lock:
        cached=_cache.get(filename)
        if cached and time.monotonic()-cached[0]<86400:return cached[1]
    owned=client is None;client=client or httpx.Client(timeout=10,follow_redirects=True)
    url=f'https://niftyindices.com/IndexConstituent/{filename}'
    try:
        response=client.get(url,params={'date':datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat()},headers={'User-Agent':'Mozilla/5.0','Accept':'text/csv,*/*','Referer':'https://niftyindices.com/'});response.raise_for_status()
        rows=[{'symbol':row['Symbol'],'name':row.get('Company Name') or row['Symbol'],
            'sector':row.get('Industry',''),'provider_symbol':f"NSE:{row['Symbol']}"}
            for row in csv.DictReader(io.StringIO(response.text.lstrip('\ufeff'))) if row.get('Symbol')]
        if not rows:raise ValueError('Membership source returned no stocks')
        result={'members':rows,'source':url,'status':'AVAILABLE','as_of':datetime.now(timezone.utc).isoformat()}
        with _lock:_cache[filename]=(time.monotonic(),result)
        return result
    finally:
        if owned:client.close()


# T-1328: the last row of each instrument this service answered, served (re-aged by its own timestamp) when the
# market-data service cannot answer a batch, so an index switch never turns into a 503 or a blank map. Bounded.
_HELD={};_HELD_MAX=2_000;_HELD_SERVE_S=900


def _quote_row(symbol,raw,now):
    price=float(raw.get('last_price',0));stamp=raw.get('timestamp')
    observed=datetime.fromisoformat(str(stamp).replace('Z','+00:00')) if stamp else None
    if observed and observed.tzinfo is None:observed=observed.replace(tzinfo=ZoneInfo('Asia/Kolkata'))
    valid=math.isfinite(price) and price>0
    age=(now-observed.astimezone(timezone.utc)).total_seconds() if observed else None
    ohlc=raw.get('ohlc') or {};close=ohlc.get('close');opened=ohlc.get('open')
    # T-835: Kite's quote carries the day's open; it was dropped here, so Movers "vs open" was always UNAVAILABLE
    day_open=float(opened) if isinstance(opened,(int,float)) and not isinstance(opened,bool) and math.isfinite(opened) and opened>0 else None
    # T-1148: a stream answer with no update since (stream.state QUIET: connected, held) keeps its last price,
    # labelled "last trade HH:MM", never STALE (the T-1327 rule); its timestamp stays the last update's own
    quiet=isinstance(raw.get('stream'),dict) and raw['stream'].get('state')=='QUIET'
    return {'instrument':symbol,'last_price':price if valid else None,'open':day_open if valid else None,
        'change_pct':round((price/close-1)*100,2) if valid and isinstance(close,(int,float)) and close>0 else None,
        'status':'INVALID' if not valid else 'VALID' if quiet or (age is not None and 0<=age<=60) else 'STALE',
        'price_label':raw['stream'].get('label') if quiet else None,
        'timestamp':observed.astimezone(timezone.utc).isoformat() if observed else None}


def _upstream_reason(error):
    """The market-data service's own words for a failed batch (its KiteError detail), else the failure class."""
    response=getattr(error,'response',None)
    if response is not None:
        try:detail=response.json().get('detail')
        except ValueError:detail=None
        return f"{detail or 'market data service unavailable'} (HTTP {response.status_code})"
    return str(error) if isinstance(error,ValueError) else f'market data service unreachable ({type(error).__name__})'


def _held_rows(symbols,now):
    """A batch the service could not answer: each instrument's last row from here, re-aged (VALID only while at most
    60 s old, as a fresh answer), else PENDING (the page asks again; never MISSING, which means Kite has no quote)."""
    rows=[]
    with _lock:hits={symbol:_HELD.get(symbol) for symbol in symbols}
    for symbol in symbols:
        hit=hits[symbol]
        if hit and time.monotonic()-hit[0]<_HELD_SERVE_S:
            row=dict(hit[1]);stamp=row.get('timestamp')
            age=(now-datetime.fromisoformat(stamp)).total_seconds() if stamp else None
            if row['status']=='VALID' and not row.get('price_label') and (age is None or age>60):row['status']='STALE'
            rows.append(row)
        else:rows.append({'instrument':symbol,'status':'PENDING'})
    return rows


def quotes(symbols,client=None):
    """One batch of at most 50 NSE quotes from the market-data service (stream first, Kite REST for the rest, T-1148).
    T-1328: an instrument the service is still fetching (its ``pending`` list) is PENDING, not MISSING, so the page asks
    again shortly; a batch the service cannot answer is served from the rows held here with ``error`` in the service's
    words (200, never a 503: the map keeps its companies and says why prices are old or still loading)."""
    if not symbols or len(symbols)>50 or any(not re.fullmatch(r'NSE:[A-Z0-9 &._-]{1,60}',symbol) for symbol in symbols):
        raise ValueError('Invalid quote selection')
    owned=client is None; client=client or httpx.Client(timeout=8)
    try:
        response=client.get(f'{_marketdata_base_url()}/api/market/quotes',
                            params=[('symbols',symbol) for symbol in symbols],
                            headers={'X-MarketMind-Caller':'server-dashboard'});response.raise_for_status()   # 24 Oct: was 'unknown' in market-data's Kite use
        payload=response.json()
        if payload.get('provider')!='KITE' or not isinstance(payload.get('quotes'),dict):
            raise ValueError('Market data service returned an invalid quote payload')
    except (httpx.HTTPError,ValueError) as error:
        now=datetime.now(timezone.utc)
        return {'quotes':_held_rows(symbols,now),'received_at':now.isoformat(),'source':'KITE','mode':'MONITOR_ONLY',
                'error':_upstream_reason(error)}
    finally:
        if owned:client.close()
    now=datetime.now(timezone.utc)   # after the answer: a body stamped during the call is not "from the future"
    pending=set(payload.get('pending') or []);rows=[];stored=time.monotonic()
    for symbol in symbols:
        raw=payload['quotes'].get(symbol)
        if not raw:rows.append({'instrument':symbol,'status':'PENDING' if symbol in pending else 'MISSING'});continue
        row=_quote_row(symbol,raw,now);rows.append(row)
        if row['status']!='INVALID':
            with _lock:_HELD[symbol]=(stored,row)
    with _lock:
        if len(_HELD)>_HELD_MAX:
            for key in sorted(_HELD,key=lambda k:_HELD[k][0])[:len(_HELD)-_HELD_MAX]:_HELD.pop(key,None)
    return {'quotes':rows,'received_at':now.isoformat(),'source':'KITE','mode':'MONITOR_ONLY'}
