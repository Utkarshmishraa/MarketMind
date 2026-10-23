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


def quotes(symbols,client=None):
    if not symbols or len(symbols)>50 or any(not re.fullmatch(r'NSE:[A-Z0-9 &._-]{1,60}',symbol) for symbol in symbols):
        raise ValueError('Invalid quote selection')
    owned=client is None; client=client or httpx.Client(timeout=8)
    try:
        response=client.get(f'{_marketdata_base_url()}/api/market/quotes',
                            params=[('symbols',symbol) for symbol in symbols]);response.raise_for_status()
        payload=response.json()
        if payload.get('provider')!='KITE' or not isinstance(payload.get('quotes'),dict):
            raise ValueError('Market data service returned an invalid quote payload')
        now=datetime.now(timezone.utc);rows=[]
        for symbol in symbols:
            raw=payload['quotes'].get(symbol)
            if not raw:rows.append({'instrument':symbol,'status':'MISSING'});continue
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
            rows.append({'instrument':symbol,'last_price':price if valid else None,'open':day_open if valid else None,
                'change_pct':round((price/close-1)*100,2) if valid and isinstance(close,(int,float)) and close>0 else None,
                'status':'INVALID' if not valid else 'VALID' if quiet or (age is not None and 0<=age<=60) else 'STALE',
                'price_label':raw['stream'].get('label') if quiet else None,
                'timestamp':observed.astimezone(timezone.utc).isoformat() if observed else None})
        return {'quotes':rows,'received_at':now.isoformat(),'source':'KITE','mode':'MONITOR_ONLY'}
    finally:
        if owned:client.close()
