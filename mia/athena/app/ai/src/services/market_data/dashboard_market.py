"""Dashboard-owned index catalogue, membership and read-only market quotes."""
import csv
import io
import math
import re
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import httpx
from src.services import kite_auth_service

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


try:  # T-374: shared per-key Kite budget; absent in a standalone checkout = no extra spacing
    import kite_limiter as _kite_limiter
    _kite_wait = _kite_limiter.acquire_sync
except ImportError:  # pragma: no cover
    def _kite_wait(family):
        return None


def membership_file(symbol):
    """Official constituent file for an index named as Kite names it (tradingsymbol), or None when no verified list exists."""
    normalized=re.sub('[^A-Z0-9]','',str(symbol or '').upper())
    for kite,official in _KITE_SPELLINGS:normalized=normalized.replace(kite,official)
    return MEMBERSHIP.get(normalized)


def headers():
    key=kite_auth_service._read_env('ZERODHA_API_KEY') or kite_auth_service._read_env('KITE_API_KEY')
    token=kite_auth_service._read_env('ZERODHA_ACCESS_TOKEN') or kite_auth_service._read_env('KITE_ACCESS_TOKEN')
    if not key or not token: raise ValueError('Kite connection required')
    return {'Authorization':f'token {key}:{token}','X-Kite-Version':'3'}


def catalogue(client=None):
    with _lock:
        cached=_cache.get('catalogue')
        if cached and time.monotonic()-cached[0]<3600:return cached[1]
    owned=client is None; client=client or httpx.Client(timeout=10)
    try:
        response=client.get('https://api.kite.trade/instruments/NSE',headers=headers());response.raise_for_status()
        rows=[{'instrument_token':int(row['instrument_token']),'provider_symbol':f"NSE:{row['tradingsymbol']}",
            'symbol':row['tradingsymbol'],'display_name':row.get('name') or row['tradingsymbol'],
            'has_members':membership_file(row['tradingsymbol']) is not None}
            for row in csv.DictReader(io.StringIO(response.text)) if row.get('segment')=='INDICES']
        if not rows: raise ValueError('No provider index catalogue')
        result={'indices':rows,'as_of':datetime.now(timezone.utc).isoformat(),'source':'KITE_INSTRUMENTS','mode':'MONITOR_ONLY'}
        with _lock:_cache['catalogue']=(time.monotonic(),result)
        return result
    finally:
        if owned:client.close()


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
        _kite_wait('quote')   # T-374: shared per-key Kite budget
        response=client.get('https://api.kite.trade/quote',headers=headers(),params=[('i',symbol) for symbol in symbols]);response.raise_for_status()
        payload=response.json()
        if payload.get('status')!='success':raise ValueError('Quote provider rejected read')
        now=datetime.now(timezone.utc);rows=[]
        for symbol in symbols:
            raw=payload.get('data',{}).get(symbol)
            if not raw:rows.append({'instrument':symbol,'status':'MISSING'});continue
            price=float(raw.get('last_price',0));stamp=raw.get('timestamp')
            observed=datetime.fromisoformat(str(stamp).replace('Z','+00:00')) if stamp else None
            if observed and observed.tzinfo is None:observed=observed.replace(tzinfo=ZoneInfo('Asia/Kolkata'))
            valid=math.isfinite(price) and price>0
            age=(now-observed.astimezone(timezone.utc)).total_seconds() if observed else None
            close=(raw.get('ohlc') or {}).get('close')
            rows.append({'instrument':symbol,'last_price':price if valid else None,
                'change_pct':round((price/close-1)*100,2) if valid and isinstance(close,(int,float)) and close>0 else None,
                'status':'INVALID' if not valid else 'VALID' if age is not None and 0<=age<=60 else 'STALE',
                'timestamp':observed.astimezone(timezone.utc).isoformat() if observed else None})
        return {'quotes':rows,'received_at':now.isoformat(),'source':'KITE','mode':'MONITOR_ONLY'}
    finally:
        if owned:client.close()
