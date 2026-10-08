"""Read-only daily broker fill capture. Account records never enter RAG/logs."""
import hashlib
import json
import math
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from collections import defaultdict, deque
from decimal import Decimal
import httpx
from src.services.wealth_db import connect_db, db_path
import os
from src.services import kite_auth_service

try:  # T-374: shared per-key Kite budget ("other" family: 10 req/s documented); absent = no extra spacing
    import kite_limiter as _kite_limiter
    _kite_wait = _kite_limiter.acquire_sync
except ImportError:  # pragma: no cover
    def _kite_wait(family):
        return None

_lock = threading.Lock()
_stop = threading.Event()
_worker = None
_snapshots = {}
_changed_until = 0.0   # monotonic: while now < this, the snapshot cache is short (a position just changed)


def _seconds(name, default):
    try:
        return max(0.0, float(os.getenv(name, str(default))))
    except ValueError:
        return default


def _client():
    return httpx.Client(timeout=8)


def cache_seconds():
    """How long a fills snapshot is reused. Normally TRADE_JOURNAL_CACHE_SECONDS (15). For
    TRADE_JOURNAL_CHANGE_WINDOW_SECONDS (30) after Kite's positions changed (mark_changed) it is
    TRADE_JOURNAL_CHANGE_CACHE_SECONDS (1), so the new fill reaches the Trade Tracker on its next poll, not up to 15 s
    later (live 8 Oct 2026: 15 of 22 entries and 11 of 21 exits were first seen without their fill).
    Kite Connect: "All other endpoints" 10 req/s per API key (https://kite.trade/docs/connect/v3/exceptions/, read
    8 Oct 2026); /trades and /user/profile also go through the shared kite_limiter."""
    if time.monotonic() < _changed_until:
        return _seconds('TRADE_JOURNAL_CHANGE_CACHE_SECONDS', 1)
    return _seconds('TRADE_JOURNAL_CACHE_SECONDS', 15)


def mark_changed():
    """Kite's positions changed (a fill happened): re-read fills promptly for the next window."""
    global _changed_until
    _changed_until = time.monotonic() + _seconds('TRADE_JOURNAL_CHANGE_WINDOW_SECONDS', 30)


def connection():
    conn = connect_db(db_path())
    conn.execute('CREATE TABLE IF NOT EXISTS broker_fills (account TEXT, trade_id TEXT, session_date TEXT, payload TEXT, PRIMARY KEY(account,trade_id,session_date))')
    conn.execute('CREATE TABLE IF NOT EXISTS broker_trade_notes (account TEXT, trade_id TEXT, session_date TEXT, payload TEXT, PRIMARY KEY(account,trade_id,session_date))')
    conn.execute('CREATE TABLE IF NOT EXISTS broker_trade_reports (account TEXT, session_date TEXT, content_hash TEXT, created_at TEXT, payload TEXT, PRIMARY KEY(account,session_date,content_hash))')
    return conn


def project_fill(raw):
    quantity = int(raw['quantity']); price = float(raw['average_price'])
    if quantity != float(raw['quantity']) or quantity <= 0 or not math.isfinite(price) or price <= 0 or raw['transaction_type'] not in {'BUY','SELL'}:
        raise ValueError('Invalid fill')
    stamp = str(raw.get('fill_timestamp') or raw.get('exchange_timestamp') or '')
    dt = datetime.fromisoformat(stamp.replace('Z','+00:00'))
    if dt.tzinfo is None: dt = dt.replace(tzinfo=ZoneInfo('Asia/Kolkata'))
    return {'trade_id':str(raw['trade_id']), 'order_id':str(raw['order_id']),
        'symbol':str(raw['tradingsymbol']), 'exchange':str(raw['exchange']),
        'product':str(raw.get('product','')), 'side':raw['transaction_type'],
        'quantity':quantity, 'price':price, 'at':dt.astimezone(timezone.utc).isoformat()}


def closed_pairs(fills):
    """FIFO same-day matched fills only; never invent overnight cost basis."""
    lots = defaultdict(deque); pairs=[]
    for fill in sorted(fills,key=lambda row:(row['at'],row['trade_id'])):
        key=(fill['exchange'],fill['symbol'],fill['product']); queue=lots[key]; remaining=fill['quantity']
        while remaining and queue and queue[0]['side'] != fill['side']:
            opening=queue[0]; matched=min(remaining,opening['remaining'])
            gross=(Decimal(str(fill['price']))-Decimal(str(opening['price'])))*matched*(1 if opening['side']=='BUY' else -1)
            pairs.append({'symbol':fill['symbol'],'quantity':matched,'entry_at':opening['at'],
                'exit_at':fill['at'],'gross_pnl':float(gross.quantize(Decimal('0.01'))),'costs':None,
                'entry_trade_id':opening['trade_id'],'exit_trade_id':fill['trade_id']})
            remaining-=matched; opening['remaining']-=matched
            if not opening['remaining']: queue.popleft()
        if remaining: queue.append({**fill,'remaining':remaining})
    return pairs


def capture(client=None, session_date=None):
    key=(kite_auth_service._read_env('ZERODHA_API_KEY') or kite_auth_service._read_env('KITE_API_KEY')).strip()
    token=(kite_auth_service._read_env('ZERODHA_ACCESS_TOKEN') or kite_auth_service._read_env('KITE_ACCESS_TOKEN')).strip()
    if not key or not token: return {'status':'UNCONFIGURED','items':[],'pairs':[]}
    cache_key=hashlib.sha256(f'{key}:{token}:{session_date or datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()}'.encode()).hexdigest()
    cached=_snapshots.get(cache_key) if client is None else None
    if cached and time.monotonic()-cached[0]<cache_seconds(): return dict(cached[1])
    owned = client is None; client=client or _client()
    headers={'Authorization':f'token {key}:{token}','X-Kite-Version':'3'}
    try:
        _kite_wait('other')
        profile=client.get('https://api.kite.trade/user/profile',headers=headers); profile.raise_for_status()
        user_id=profile.json().get('data',{}).get('user_id')
        if not user_id: raise ValueError('Missing account identity')
        account=hashlib.sha256(str(user_id).encode()).hexdigest()
        _kite_wait('other')
        response=client.get('https://api.kite.trade/trades',headers=headers); response.raise_for_status()
        if response.json().get('status') != 'success': raise ValueError('Broker rejected read')
        now=datetime.now(timezone.utc); today=now.astimezone(ZoneInfo('Asia/Kolkata')).date().isoformat()
        selected=session_date or today
        if selected>today: raise ValueError('Future session unavailable')
        fills=[project_fill(raw) for raw in response.json()['data']]
        with _lock:
            conn=connection()
            try:
                with conn:
                    for fill in fills:
                        session=datetime.fromisoformat(fill['at']).astimezone(ZoneInfo('Asia/Kolkata')).date().isoformat()
                        conn.execute('INSERT OR IGNORE INTO broker_fills VALUES (?,?,?,?)',(account,fill['trade_id'],session,json.dumps(fill)))
                rows=conn.execute('SELECT payload FROM broker_fills WHERE account=? AND session_date=?',(account,selected)).fetchall()
                notes=conn.execute('SELECT trade_id,payload FROM broker_trade_notes WHERE account=? AND session_date=?',(account,selected)).fetchall()
                sessions=[row[0] for row in conn.execute('SELECT DISTINCT session_date FROM broker_fills WHERE account=? ORDER BY session_date DESC LIMIT 100',(account,))]
            finally: conn.close()
        items=[json.loads(row[0]) for row in rows]; pairs=closed_pairs(items)
        report={'methodology_version':'same-day-fifo-v1','session_date':selected,'fill_count':len(items),
            'matched_portions':len(pairs),'gross_pnl':round(sum(p['gross_pnl'] for p in pairs),2),
            'reviewed_fills':len(notes),'costs_verified':False,'overnight_basis_verified':False,
            'system_comparison':'USER_RECORDED_REFERENCES_ONLY','liquid_comparison':'USER_RECORDED_OBSERVATIONS_ONLY'}
        local=now.astimezone(ZoneInfo('Asia/Kolkata'))
        # T-360: freeze today's report only after the F&O close of the session schedule (15:40 since 3 Aug 2026), so a
        # valid 15:30-15:40 fill is never left out; no schedule row -> not frozen today.
        from src.services.market_state_service import fo_close_minutes
        fo_close=fo_close_minutes(local.date())
        if items and (selected<today or (fo_close is not None and local.hour*60+local.minute>=fo_close)):
            encoded=json.dumps(report,sort_keys=True);digest=hashlib.sha256(encoded.encode()).hexdigest()
            conn=connection()
            try:
                with conn: conn.execute('INSERT OR IGNORE INTO broker_trade_reports VALUES (?,?,?,?,?)',(account,selected,digest,now.isoformat(),encoded))
            finally:conn.close()
        result={'status':'AVAILABLE' if selected==today or items else 'NO_CAPTURED_HISTORY','session_date':selected,'available_sessions':sessions,'as_of':now.isoformat(),'items':items,'report':report,
            'coverage':'Broker current-day fills plus locally captured history; pre-capture history is unavailable',
            'pairs':pairs,'notes':{row[0]:json.loads(row[1]) for row in notes},
            'wins':sum(p['gross_pnl']>0 for p in pairs),'losses':sum(p['gross_pnl']<0 for p in pairs),
            'flat':sum(p['gross_pnl']==0 for p in pairs), 'gross_pnl':round(sum(p['gross_pnl'] for p in pairs),2),
            'limitations':['Same-day matched fills only; overnight position basis is not reconstructed.',
                'Brokerage, taxes and fees are unavailable; gross result is not net P&L.',
                'System/Liquid comparison requires explicit review notes; no causal failure diagnosis is inferred.'],
            '_account':account}
        if owned:
            _snapshots.clear()
            _snapshots[cache_key]=(time.monotonic(),dict(result))
        return result
    except Exception as error:
        return {'status':'UNAVAILABLE','error_class':type(error).__name__,'items':[],'pairs':[]}
    finally:
        if owned: client.close()


def save_note(trade_id, note, session_date=None):
    state=capture(session_date=session_date); account=state.get('_account')
    if not account or trade_id not in {row['trade_id'] for row in state['items']}:
        raise ValueError('Fill unavailable in current account session')
    conn=connection()
    try:
        with conn: conn.execute('INSERT OR REPLACE INTO broker_trade_notes VALUES (?,?,?,?)',(account,trade_id,state['session_date'],json.dumps({**note,'reviewed_at':datetime.now(timezone.utc).isoformat()})))
        _snapshots.clear()
    finally: conn.close()


def start():
    global _worker
    if _worker and _worker.is_alive(): return
    _stop.clear()
    def loop():
        while not _stop.is_set():
            capture()
            _stop.wait(60)
    _worker=threading.Thread(target=loop,daemon=True,name='broker-fill-capture'); _worker.start()


def stop(): _stop.set()
