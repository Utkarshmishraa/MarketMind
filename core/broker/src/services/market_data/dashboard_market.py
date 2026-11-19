"""Dashboard-owned index catalogue, membership and read-only market quotes."""
import csv
import importlib.util
import io
import json
import logging
import math
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import httpx
from shared.contracts import market_data_client
from src.core import http_clients

log=logging.getLogger(__name__)
_cache={}; _lock=threading.Lock()
MEMBERSHIP={
    'NIFTY50':'ind_nifty50list.csv', 'NIFTYNEXT50':'ind_niftynext50list.csv',
    'NIFTY100':'ind_nifty100list.csv', 'NIFTY200':'ind_nifty200list.csv',
    'NIFTY500':'ind_nifty500list.csv', 'NIFTYMIDCAP50':'ind_niftymidcap50list.csv',
    'NIFTYMIDCAP100':'ind_niftymidcap100list.csv', 'NIFTYMIDCAP150':'ind_niftymidcap150list.csv',
    'NIFTYSMALLCAP100':'ind_niftysmallcap100list.csv', 'NIFTYBANK':'ind_niftybanklist.csv',
    'NIFTYIT':'ind_niftyitlist.csv', 'NIFTYFINSERVICE':'ind_niftyfinancelist.csv',
    # Official niftyindices.com files already used by backtest (nifty_total_market) and the selection universe.
    'NIFTYSMALLCAP250':'ind_niftysmallcap250list.csv', 'NIFTYTOTALMARKET':'ind_niftytotalmarket_list.csv',
    # T-4007: Kite's "NIFTY MID SELECT" (Nifty Midcap Select, 25 companies) and "NIFTY FPI 150" (Nifty India FPI 150).
    # NSE Indices' official files, read 19 Nov 2026: https://archives.nseindia.com/content/indices/
    # ind_niftymidcapselect_list.csv (25 rows) and .../ind_niftyIndiaFPI150_list.csv (150 rows; the file name is
    # case-sensitive: the lower-case spelling answers 404). Their first copy is config/index_members.json.
    'NIFTYMIDSELECT':'ind_niftymidcapselect_list.csv', 'NIFTYFPI150':'ind_niftyIndiaFPI150_list.csv',
}
# Kite's instrument list spells some indices differently from niftyindices.com ("NIFTY SMLCAP 100", "NIFTY TOTAL MKT").
_KITE_SPELLINGS=(('SMLCAP','SMALLCAP'),('TOTALMKT','TOTALMARKET'))


def _marketdata_base_url():
    return market_data_client.base_url()   # T-2643: the one market-data URL rule


def membership_file(symbol):
    """Official constituent file for an index named as Kite names it (tradingsymbol), or None when NSE publishes none."""
    normalized=re.sub('[^A-Z0-9]','',str(symbol or '').upper())
    for kite,official in _KITE_SPELLINGS:normalized=normalized.replace(kite,official)
    return MEMBERSHIP.get(normalized)


def hand_read_list(symbol):
    """T-4008: the dated hand-read list (config/index_members.json through core/index_constituents.py) of an index named
    as Kite names it ("SENSEX", "BANKEX", "SNSX50"), for an index with no official file to download; None when it has
    none or its copy is not usable (short, repeated, no source: never a shrunken index)."""
    from shared.contracts.kite_names import index_root
    root=index_root(str(symbol or '').split(':')[-1])
    if not root or membership_file(symbol):return None
    got=_constituents().load_index_list(root)
    return got if got.rows else None


def has_member_list(symbol):
    return membership_file(symbol) is not None or hand_read_list(symbol) is not None


# T-2657 (perf probe 2 Nov: p50 1.8 ms, p95 760 ms): the first catalogue read of a session day, and the first after
# every restart (the night rest restarts the stack each morning), fetched and parsed the whole NSE instrument dump on
# the request path. Now the catalogue is built once per instrument-list version (ist_day + as_of), the last good one
# is kept in memory and on disk, and a read with no current list serves that last good catalogue (labelled STALE when
# it is an earlier session's) while ONE background rebuild reads the list. Only with nothing stored does a read wait.
# The list is read as often as before (once per session day, instrument_catalogue's one policy): no extra reads.
_CATALOGUE_FILE='index_catalogue.json'
_catalogue_state={'version':None,'result':None,'worker':None}


def _catalogue_path():
    from src.core.settings import get_settings
    return get_settings().data_dir/_CATALOGUE_FILE


def _list_version(listing):
    return (listing['ist_day'],listing['as_of'],len(listing['rows']))


def _bse_rows():
    """T-4008: the catalogue's BSE indices. The list read is Kite's NSE one, so no BSE index had a row and Home said
    "no company list recorded" for SENSEX, BANKEX and SENSEX 50 although their dated lists are in hand. One row per
    BSE index whose usable hand-read list (config/index_members.json, list owner BSE) is in hand, named the way Kite
    names it ("BSE:SENSEX", "BSE:SNSX50"); its companies are priced on the list's own exchange (NSE), said in the
    member answer. An index with no usable list gets no row (never a row that promises members it cannot serve)."""
    from shared.contracts.kite_names import BSE_INDEX_ROOTS,INDEX_SPOT_NAMES
    rows=[]
    for root in BSE_INDEX_ROOTS:
        spot=INDEX_SPOT_NAMES[root];got=_constituents().load_index_list(root)
        if not got.rows or got.list_owner!='BSE':continue
        rows.append({'instrument_token':None,'provider_symbol':f'BSE:{spot}','symbol':spot,'display_name':got.index or spot,
                     'exchange':'BSE','has_members':has_member_list(spot)})
    return rows


def _build_catalogue(listing):
    """The catalogue of one instrument-list version: built once, kept in memory, written to disk."""
    version=_list_version(listing)
    with _lock:
        if _catalogue_state['version']==version:return _catalogue_state['result']
    rows=[{'instrument_token':int(row['instrument_token']),'provider_symbol':f"NSE:{row['tradingsymbol']}",
        'symbol':row['tradingsymbol'],'display_name':row.get('name') or row['tradingsymbol'],
        'has_members':has_member_list(row['tradingsymbol'])}
        for row in listing['rows'] if row.get('segment')=='INDICES']
    if not rows: raise ValueError('No provider index catalogue')
    rows+=_bse_rows()
    result={'indices':rows,'as_of':listing['as_of'],'ist_day':listing['ist_day'],'source':'KITE_INSTRUMENTS','mode':'MONITOR_ONLY'}
    with _lock:_catalogue_state.update(version=version,result=result)
    try:
        path=_catalogue_path();path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_name(path.name+'.tmp')
        tmp.write_text(json.dumps({'schema_version':1,**result},ensure_ascii=False),encoding='utf-8');os.replace(tmp,path)
    except OSError as error:log.warning('index catalogue store not written (%s); served from memory',error)
    return result


def _last_catalogue():
    """The last good catalogue (memory, else the disk copy from before a restart), or None."""
    with _lock:
        if _catalogue_state['result'] is not None:return _catalogue_state['result']
    try:
        payload=json.loads(_catalogue_path().read_text(encoding='utf-8'))
        rows=payload['indices']
        if not rows or not all(isinstance(r,dict) and r.get('symbol') and r.get('provider_symbol') for r in rows):
            raise ValueError('no valid index rows')
        result={key:payload[key] for key in ('indices','as_of','ist_day','source','mode')}
    except FileNotFoundError:return None
    except (OSError,ValueError,KeyError,TypeError) as error:
        log.warning('index catalogue store unusable (%s); reading the list again',error);return None
    with _lock:
        if _catalogue_state['result'] is None:_catalogue_state['result']=result
        return _catalogue_state['result']


def _rebuild_catalogue():
    from src.services import instrument_catalogue
    try:_build_catalogue(instrument_catalogue.instrument_catalogue('NSE'))
    except Exception as error:log.warning('index catalogue rebuild failed (%s); the last good one is served',error)


def _start_catalogue_rebuild():
    """The one background rebuild: started now, or the one already running."""
    with _lock:
        worker=_catalogue_state['worker']
        if worker is None or not worker.is_alive():
            worker=threading.Thread(target=_rebuild_catalogue,name='index-catalogue-rebuild',daemon=True)
            _catalogue_state['worker']=worker;worker.start()
    return worker


def catalogue(client=None):
    """NSE index catalogue from today's Kite instrument list (T-963: the one per-IST-day list in instrument_catalogue;
    as_of is that list's fetch time, not this call's). With no current list it never waits while a last good
    catalogue exists (T-2657): that one is served, STALE when an earlier session's, while one rebuild runs."""
    from src.services import instrument_catalogue
    listing=instrument_catalogue.cached_instrument_catalogue('NSE')
    if listing is not None:return _build_catalogue(listing)
    last=_last_catalogue()
    if last is None:   # nothing stored anywhere (first run): the read waits for the list once
        return _build_catalogue(instrument_catalogue.instrument_catalogue('NSE',client=client))
    _start_catalogue_rebuild()
    if last['ist_day']==instrument_catalogue._list_day():return last
    return {**last,'quality':'STALE','stale_reason':f"index list from {last['ist_day']}; today's list is being read"}


# Index member lists (24 Oct, the post-restart 503): the last good list of each index is kept on disk and served at
# once, labelled with its as-of time and STALE once older than MEMBERS_REFRESH_S; a refresh runs in a background thread
# (one per index at a time) and a read waits for it only when nothing is stored, at most MEMBERS_FIRST_WAIT_S.
# Root cause it replaces: members() fetched niftyindices.com inline and kept the list in memory only (lost at every
# restart), and niftyindices.com answered a 302 loop (up to 20 slow hops, 3-12 s, then an error), so the first read
# after a restart took 6-12 s and ended in a 503. NSE's archive host serves the same official files directly (the host
# market_events already reads the NIFTY 50 list from, core/config/market_events.yaml; 200 in ~0.1 s on 24 Oct).
MEMBERS_SOURCE='https://archives.nseindia.com/content/indices/'
MEMBERS_REFRESH_S=86_400   # one fetch a day: lists change at the semi-annual review and on corporate actions
MEMBERS_FIRST_WAIT_S=2.0   # nothing stored: the longest a read waits for the first download
MEMBERS_RETRY_S=60         # after a failed download with nothing stored, reads answer 503 at once for this long
_MEMBERS_TIMEOUT=httpx.Timeout(6.0,connect=3.0)
_NIFTY50_FILE='ind_nifty50list.csv'
_refreshing={};_member_failures={}


class MembersUnavailable(RuntimeError):
    """No stored list for this index and the official file could not be read; the message says why."""


def _members_dir():
    from src.core.settings import get_settings
    return get_settings().data_dir/'index_members'


def _constituents():
    """core/index_constituents.py (the shared dated NIFTY 50 list: nightly copy, else the checked-in verified copy),
    loaded by file the way market_state_service loads shared.session (standard library only)."""
    mod=sys.modules.get('index_constituents')
    if mod is None:
        spec=importlib.util.spec_from_file_location('index_constituents',Path(__file__).resolve().parents[4]/'index_constituents.py')
        mod=importlib.util.module_from_spec(spec);sys.modules['index_constituents']=mod;spec.loader.exec_module(mod)
    return mod


def _read_stored(filename):
    """The list last written for this file, or None (missing; or unreadable/invalid: logged, then fetched again)."""
    path=_members_dir()/f'{filename}.json'
    try:
        payload=json.loads(path.read_text(encoding='utf-8'))
        rows=payload['members'];fetched=datetime.fromisoformat(payload['fetched_at'])
        if not rows or not all(isinstance(r,dict) and r.get('symbol') and r.get('provider_symbol') for r in rows):
            raise ValueError('no valid member rows')
        return {'members':rows,'source':str(payload['source']),'fetched_at':fetched}
    except FileNotFoundError:return None
    except (OSError,ValueError,KeyError,TypeError) as error:
        log.warning('index member store %s unusable (%s); fetching again',path,error);return None


def _nifty50_seed():
    """NIFTY 50 with nothing stored here: the shared dated list (its fetched_on day is the as-of)."""
    got=_constituents().load_nifty50()
    if not got.rows or not got.fetched_on:return None
    return {'members':[{'symbol':r['symbol'],'name':r.get('company') or r['symbol'],'sector':r.get('industry',''),
                        'provider_symbol':f"NSE:{r['symbol']}"} for r in got.rows],
            'source':got.source_url or MEMBERS_SOURCE+_NIFTY50_FILE,
            'fetched_at':_day_start(got.fetched_on)}


def _list_rows(got):
    """Member rows of a hand-read list: each company quoted on the list's price exchange."""
    return [{'symbol':r['symbol'],'name':r.get('company') or r['symbol'],'sector':r.get('industry',''),
             'provider_symbol':f"{got.price_exchange or 'NSE'}:{r['symbol']}"} for r in got.rows]


def _day_start(day):
    return datetime(day.year,day.month,day.day,tzinfo=timezone.utc)


def _first_copy(filename):
    """T-4007: an NSE file with nothing stored here yet: its dated first copy in config/index_members.json (the list
    whose source is this very file), served with its own read day until the daily read of the file replaces it."""
    lists=_constituents()
    for key in lists.index_list_keys():
        got=lists.load_index_list(key)
        if got.rows and got.source_url==MEMBERS_SOURCE+filename:
            return {'members':_list_rows(got),'source':got.source_url,'fetched_at':_day_start(got.retrieved_on)}
    return None


def _stored(filename):
    with _lock:hit=_cache.get(filename)
    if hit:return hit
    entry=_read_stored(filename) or (_nifty50_seed() if filename==_NIFTY50_FILE else _first_copy(filename))
    if entry:
        with _lock:entry=_cache.setdefault(filename,entry)
    return entry


def _age_s(entry):
    return (datetime.now(timezone.utc)-entry['fetched_at']).total_seconds()


def _download(filename,client):
    owned=client is None;client=client or httpx.Client(timeout=_MEMBERS_TIMEOUT,max_redirects=2)
    url=MEMBERS_SOURCE+filename
    try:
        response=client.get(url,headers={'User-Agent':'Mozilla/5.0','Accept':'text/csv,*/*'});response.raise_for_status()
    finally:
        if owned:client.close()
    rows=[{'symbol':row['Symbol'].strip(),'name':row.get('Company Name') or row['Symbol'].strip(),
        'sector':row.get('Industry',''),'provider_symbol':f"NSE:{row['Symbol'].strip()}"}
        for row in csv.DictReader(io.StringIO(response.text.lstrip('\ufeff'))) if (row.get('Symbol') or '').strip()]
    if not rows:raise ValueError('NSE index file had no stocks')
    return {'members':rows,'source':url,'fetched_at':datetime.now(timezone.utc)}


def _write_stored(filename,entry):
    folder=_members_dir();folder.mkdir(parents=True,exist_ok=True)
    path=folder/f'{filename}.json';tmp=folder/f'{filename}.json.tmp'
    tmp.write_text(json.dumps({'schema_version':1,'file':filename,'source':entry['source'],
        'fetched_at':entry['fetched_at'].isoformat(),'members':entry['members']},ensure_ascii=False),encoding='utf-8')
    os.replace(tmp,path)


def _refresh(filename,client):
    try:entry=_download(filename,client)
    except (httpx.HTTPError,ValueError,KeyError) as error:
        reason=(f'NSE index file {filename} failed (HTTP {error.response.status_code})' if isinstance(error,httpx.HTTPStatusError)
                else f'NSE index file {filename} failed ({type(error).__name__}: {error})')
        log.warning('index members refresh: %s',reason)
        with _lock:_member_failures[filename]=(time.monotonic(),reason)
        return
    with _lock:_cache[filename]=entry;_member_failures.pop(filename,None)
    try:_write_stored(filename,entry)
    except OSError as error:log.warning('index member store not written for %s (%s); served from memory',filename,error)


def _start_refresh(filename,client):
    """The one refresh of this index: started now, or the one already running."""
    with _lock:
        worker=_refreshing.get(filename)
        if worker is None or not worker.is_alive():
            worker=threading.Thread(target=_refresh,args=(filename,client),name=f'index-members-{filename}',daemon=True)
            _refreshing[filename]=worker;worker.start()
    return worker


def _answer(entry,filename):
    stale=_age_s(entry)>MEMBERS_REFRESH_S
    result={'members':entry['members'],'source':entry['source'],'status':'AVAILABLE','as_of':entry['fetched_at'].isoformat(),
            'quality':'STALE' if stale else 'FRESH','refresh_hours':MEMBERS_REFRESH_S//3600}
    if stale:
        with _lock:failed=_member_failures.get(filename)
        result['stale_reason']=(f"list from {entry['fetched_at'].date().isoformat()}, older than its daily refresh; "
                                + (failed[1] if failed else 'refresh running'))
    return result


def _hand_read_answer(got):
    """T-4008: a hand-read list as a member answer: its source page and title, the day it was read (as_of), whose index
    it is and the exchange its companies are priced on (a BSE index's companies are priced on NSE: said, never hidden).
    STALE once older than the list's own re-read limit; no download ever refreshes it."""
    stale=got.status!='FRESH'
    result={'members':_list_rows(got),'source':got.source_url,'source_title':got.source_title,'status':'AVAILABLE',
            'as_of':_day_start(got.retrieved_on).isoformat(),'quality':'STALE' if stale else 'FRESH',
            'list_owner':got.list_owner or 'NSE','price_exchange':got.price_exchange or 'NSE','expected_count':got.expected_count}
    if stale:
        day=f'{got.retrieved_on.day} {got.retrieved_on:%b %Y}'
        result['stale_words']=f'list read on {day}, past its {got.max_age_days}-day re-read'
        result['stale_reason']=f"{result['stale_words']}; it is read by hand from {got.source_url}"
    return result


def members(symbol,client=None):
    """An index's member list: the stored list at once (STALE past its refresh period, refreshed in the background);
    with nothing stored, the first download is awaited at most MEMBERS_FIRST_WAIT_S, else MembersUnavailable. An index
    with no official file answers from its dated hand-read list; one with neither answers UNSUPPORTED."""
    filename=membership_file(symbol)
    if not filename:
        got=hand_read_list(symbol)
        return _hand_read_answer(got) if got else {'members':[],'status':'UNSUPPORTED','source':None}
    entry=_stored(filename)
    with _lock:failed=_member_failures.get(filename)
    retry=not (failed and time.monotonic()-failed[0]<MEMBERS_RETRY_S)
    if entry:
        if retry and _age_s(entry)>MEMBERS_REFRESH_S:_start_refresh(filename,client)
        return _answer(entry,filename)
    if retry:
        _start_refresh(filename,client).join(MEMBERS_FIRST_WAIT_S)
        entry=_stored(filename)
        if entry:return _answer(entry,filename)
        with _lock:failed=_member_failures.get(filename)
    raise MembersUnavailable(f'{failed[1]}; no stored list yet' if failed else
                             f'NSE index file {filename} still downloading; no stored list yet, ask again shortly')


# T-1328: the last row of each instrument this service answered, served (re-aged by its own timestamp) when the
# market-data service cannot answer a batch, so an index switch never turns into a 503 or a blank map. Bounded.
_HELD={};_HELD_MAX=2_000;_HELD_SERVE_S=900
QUOTE_LIVE_S=60   # in session a quote older than this is STALE (UNCALIBRATED display rule)


def _closed_session(now):
    """Off-market (``bars_final_at``: the session's bars have settled): the IST day of the session that ended, whose
    last prices hold until the next pre-open. None while prices can move or the calendar cannot say (fail closed)."""
    from src.services import market_state_service as ms
    final=ms.settled_since(now)
    return ms.ist_today(final) if final is not None else None


def _is_quiet(raw):
    return isinstance(raw.get('stream'),dict) and raw['stream'].get('state')=='QUIET'


PREVIOUS_SESSION_LABEL='no trade today yet'


def _moves_day(now):
    """T-1945: the IST day whose moves the map shows once today's continuous open (shared.session
    ``session_open_at``, CM) has passed on a trading day; also when the calendar cannot say (fail closed: an older
    quote never passes for today's move). None before today's open and on a non-trading day: the previous close
    holds (labelled 'close <day>' off-market, the page's last-close view in the pre-open)."""
    from src.services import market_state_service as ms
    today=ms.ist_today(now)
    trading=ms.is_trading_day(today)
    if trading is False:return None
    opens=ms.session_open_at(today)
    if trading is True and opens is not None and ms.ist_now(now)<opens:return None
    return today


def _status(age,observed,closed,quiet,moves_day=None):
    """(status, label, today) of a quote by the market's phase. Off-market (``closed``: the session whose last prices
    hold) a quote stamped on or after that day is its last price (VALID, 'close <day>'), an older one STALE. While
    prices can move (``closed`` None) and today's session has opened (``moves_day``, _moves_day) a quote stamped on an
    earlier IST day is the previous session's (T-1945: its move is not today's move, so ``today`` is False and the
    row carries no move); else in session at most QUOTE_LIVE_S old (or a QUIET stream answer)."""
    from src.services import market_state_service as ms
    if closed is not None and observed is not None:
        if ms.ist_today(observed)>=closed:return 'VALID',f"close {closed.strftime('%d %b')}",True
        return 'STALE',None,True
    if moves_day is not None and observed is not None and ms.ist_today(observed)<moves_day:return 'STALE',PREVIOUS_SESSION_LABEL,False
    if quiet:return 'VALID',None,True
    return ('VALID' if age is not None and 0<=age<=QUOTE_LIVE_S else 'STALE'),None,True


def _quote_row(symbol,raw,now,closed=None,moves_day=None):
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
    quiet=_is_quiet(raw)
    status,label,today=_status(age,observed,closed,quiet,moves_day)
    move=valid and today and isinstance(close,(int,float)) and close>0
    return {'instrument':symbol,'last_price':price if valid else None,'open':day_open if valid and today else None,
        'change_pct':round((price/close-1)*100,2) if move else None,
        'status':'INVALID' if not valid else status,
        'price_label':raw['stream'].get('label') if quiet and today else label,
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
    """A batch the service could not answer: each instrument's last row from here, re-aged by the same phase rule as
    a fresh answer (``_status``), else PENDING (the page asks again; never MISSING, which means Kite has no quote)."""
    rows=[];closed=_closed_session(now);moves_day=_moves_day(now)
    with _lock:hits={symbol:_HELD.get(symbol) for symbol in symbols}
    for symbol in symbols:
        hit=hits[symbol]
        if hit and time.monotonic()-hit[0]<_HELD_SERVE_S:
            row=dict(hit[1]);quiet=row.pop('_quiet',False);stamp=row.get('timestamp')
            observed=datetime.fromisoformat(stamp) if stamp else None
            age=(now-observed).total_seconds() if observed else None
            if row['status']=='VALID':
                row['status'],label,today=_status(age,observed,closed,quiet,moves_day)
                if not quiet or not today:row['price_label']=label
                if not today:row['change_pct']=row['open']=None   # T-1945: the previous session's move is not today's
            rows.append(row)
        else:rows.append({'instrument':symbol,'status':'PENDING'})
    return rows


# T-2880 (live 5 Nov 10:13: /kite/dashboard/quotes 801 ms p95 against 500 ms): every read waited for the market-data
# service's /api/market/quotes, which itself waits for Kite REST when the stream holds none of a batch's names (NIFTY 500
# = 10 batches of 50 at once, the Kite quote family at 0.8 a second), also for a batch answered seconds before (another
# view, the 3 s PENDING retries). Now each batch's last market-data answer is kept: younger than QUOTES_FRESH_S it is
# served as is; younger than the stale window (QUOTES_STALE_S while the answers are watched, no limit outside them:
# market_state_service.stale_limit, the one rule) it is served at once while ONE background read replaces it. Every
# row is re-aged on each read by its own quote time (_status), and ``answered_at`` / ``answer_age_s`` say when the
# market-data service gave the batch. Technical bounds (load control), not market values; no extra Kite call.
QUOTES_FRESH_S=5.0;QUOTES_STALE_S=30.0;_BATCHES_MAX=64
_QUOTES_TIMEOUT_S=8.0   # T-2996: the shared market-data quote client (was httpx.Client(timeout=8) per read)
_BATCHES={};_BATCH_REFRESHING=set()


def _start_thread(fn):threading.Thread(target=fn,name='dashboard-quotes-refresh',daemon=True).start()


_spawn=_start_thread


def _quotes_stale_s():
    from src.services import market_state_service as ms
    return ms.stale_limit(QUOTES_STALE_S)()


def clear_quote_batches():
    with _lock:_BATCHES.clear();_BATCH_REFRESHING.clear()


def _fetch(symbols,client=None):
    """market-data's answer for one batch (its validated payload); raises httpx.HTTPError / ValueError."""
    client=client or http_clients.shared('market-data-quotes',_QUOTES_TIMEOUT_S)   # T-2996: one client per process (was one per read)
    response=client.get(f'{_marketdata_base_url()}/api/market/quotes',
                        params=[('symbols',symbol) for symbol in symbols],
                        headers={'X-MarketMind-Caller':'server-dashboard'});response.raise_for_status()   # 24 Oct: was 'unknown' in market-data's Kite use
    payload=response.json()
    if payload.get('provider')!='KITE' or not isinstance(payload.get('quotes'),dict):
        raise ValueError('Market data service returned an invalid quote payload')
    return payload


def _rows(symbols,payload,now,hold):
    pending=set(payload.get('pending') or []);rows=[];stored=time.monotonic();closed=_closed_session(now);moves_day=_moves_day(now)
    for symbol in symbols:
        raw=payload['quotes'].get(symbol)
        if not raw:rows.append({'instrument':symbol,'status':'PENDING' if symbol in pending else 'MISSING'});continue
        row=_quote_row(symbol,raw,now,closed,moves_day);rows.append(row)
        if hold and row['status']!='INVALID':
            with _lock:_HELD[symbol]=(stored,{**row,'_quiet':_is_quiet(raw)})
    if hold:
        with _lock:
            if len(_HELD)>_HELD_MAX:
                for key in sorted(_HELD,key=lambda k:_HELD[k][0])[:len(_HELD)-_HELD_MAX]:_HELD.pop(key,None)
    return rows


def _keep_batch(key,payload):
    """A new market-data answer for ``key``: kept with its monotonic and wall time; its rows become the held rows."""
    answered=datetime.now(timezone.utc)
    _rows(list(key),payload,answered,True)
    with _lock:
        _BATCHES[key]=(time.monotonic(),payload,answered)
        while len(_BATCHES)>_BATCHES_MAX:_BATCHES.pop(min(_BATCHES,key=lambda k:_BATCHES[k][0]))
    return _BATCHES[key]


def _refresh_batch(key):
    try:_keep_batch(key,_fetch(list(key)))
    except (httpx.HTTPError,ValueError) as error:   # the kept answer stays; the next stale read tries again
        log.warning('dashboard_quotes_refresh_failed reason=%s',type(error).__name__)
    finally:
        with _lock:_BATCH_REFRESHING.discard(key)


def quotes(symbols,client=None):
    """One batch of at most 50 NSE quotes from the market-data service (stream first, Kite REST for the rest, T-1148).
    T-1328: an instrument the service is still fetching (its ``pending`` list) is PENDING, not MISSING, so the page asks
    again shortly; a batch the service cannot answer is served from the rows held here with ``error`` in the service's
    words (200, never a 503: the map keeps its companies and says why prices are old or still loading).
    T-2880: a batch answered recently is served from its kept answer (see QUOTES_FRESH_S above)."""
    if not symbols or len(symbols)>50 or any(not re.fullmatch(r'NSE:[A-Z0-9 &._-]{1,60}',symbol) for symbol in symbols):
        raise ValueError('Invalid quote selection')
    key=tuple(symbols);start=False
    with _lock:
        hit=_BATCHES.get(key);age=time.monotonic()-hit[0] if hit else None
        if hit is not None and age>=QUOTES_FRESH_S:
            if age<_quotes_stale_s():
                start=key not in _BATCH_REFRESHING
                if start:_BATCH_REFRESHING.add(key)
            else:hit=None
    if start:_spawn(lambda:_refresh_batch(key))
    if hit is None:
        try:hit=_keep_batch(key,_fetch(symbols,client))
        except (httpx.HTTPError,ValueError) as error:
            now=datetime.now(timezone.utc)
            return {'quotes':_held_rows(symbols,now),'received_at':now.isoformat(),'source':'KITE','mode':'MONITOR_ONLY',
                    'error':_upstream_reason(error)}
    now=datetime.now(timezone.utc)   # after the answer: a body stamped during the call is not "from the future"
    at,payload,answered=hit
    return {'quotes':_rows(symbols,payload,now,False),'received_at':now.isoformat(),'source':'KITE','mode':'MONITOR_ONLY',
            'answered_at':answered.isoformat(),'answer_age_s':round(max(0.0,time.monotonic()-at),1)}
