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
from src.services import kite_auth_service, market_state_service

try:  # T-374: shared per-key Kite budget ("other" family: 10 req/s documented); absent = no extra spacing
    import kite_limiter as _kite_limiter
    _kite_wait = _kite_limiter.acquire_sync
except ImportError:  # pragma: no cover
    def _kite_wait(family, account=None):
        return None

_lock = threading.Lock()
_stop = threading.Event()
_worker = None
_snapshots = {}
_changed_until = 0.0   # monotonic: while now < this, the snapshot cache is short (a position just changed)
_wake = threading.Event()   # T-1770: a position change wakes the capture loop at once (the read no longer captures)
# T-1770: the last capture of this process: whose fills the read serves, when they were captured, how the last try went
_last = {'account': None, 'captured_at': None, 'status': None, 'error_class': None}
# T-3313: each further Kite account (kite_limits.yaml accounts) has its own last capture and snapshot cache; the
# primary account keeps ``_last`` / ``_snapshots``, so a one-account machine is unchanged.
_last_by_account = {}
_snapshots_by_account = {}


def _primary(account):
    return not account or account == kite_auth_service.PRIMARY_ACCOUNT


def _last_of(account):
    if _primary(account):
        return _last
    return _last_by_account.setdefault(account, {'account': None, 'captured_at': None, 'status': None, 'error_class': None})


def _snapshots_of(account):
    return _snapshots if _primary(account) else _snapshots_by_account.setdefault(account, {})


def _wait(family, account):
    """The account's own Kite budget (T-3313); the primary account's call is the one it always made."""
    return _kite_wait(family) if _primary(account) else _kite_wait(family, account=account)
# G1 (time-awareness audit, 24 Oct 2026): background capture timing (OPERATIONS values; the times themselves come
# from shared.session, see plan()).
SESSION_CAPTURE_SECONDS = 60.0     # while fills can appear
UNVERIFIED_CAPTURE_SECONDS = 300.0  # a day the calendar cannot verify, or a failed final read
RECHECK_SECONDS = 1800.0           # longest sleep before the calendar is re-read (no Kite call)
_FAILURES = kite_auth_service.FailureMemory()


def _now():
    return datetime.now(timezone.utc)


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
    _wake.set()   # T-1770: the capture loop reads the new fill now, so the Tracker's next (stored) read carries it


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


# ── T-406: who placed each fill's order, joined from the order book (GET /orders, read-only) ────────────────────
# Kite /trades rows carry no placed_by, tag or status, so each fill is joined to its order by order_id.
# Sources (read 8 Oct 2026):
#   https://kite.trade/docs/connect/v3/orders/ : placed_by "ID of the user that placed the order. This may differ
#     from the user's ID for orders placed outside of Kite, for instance, by dealers at the brokerage"; tag
#     (optional, max 20 chars), variety (regular, amo, co, iceberg, auction), status, status_message.
#   https://kite.trade/forum/discussion/comment/42508/ (Zerodha, Mar 2023): RMS-placed orders "carry the RMS dealer
#     IDs", e.g. MIS square-off orders and margin-shortfall square-offs.
#   https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/auto-square-off :
#     Zerodha squares off open MIS/CO positions (Rs 50 + GST); it does not say how the order is marked.
# UNVERIFIED (never used to classify): the exact placed_by value of a square-off order (e.g. "ADMIN" or a specific
# RMS id) and any tag / status_message wording; they are shown as evidence only.
ORDER_YOUR = 'YOUR_ORDER'
ORDER_BROKER_SQUARE_OFF = 'BROKER_SQUARE_OFF'
ORDER_BROKER_PLACED = 'BROKER_PLACED'
ORDER_UNKNOWN = 'UNKNOWN'
_order_books = {}   # cache_key -> (monotonic, {order_id: derived evidence inputs}); never the raw body


def _clean(value, limit=40):
    """A short printable broker label (tag, variety, status message) or None."""
    if value is None: return None
    text = ''.join(ch for ch in str(value) if ch.isprintable()).strip()
    return text[:limit] or None


def masked_user(account):
    """The account's user id as shown downstream: a token derived from the hashed account, never the raw id."""
    return f'acct-{account[:12]}'


def order_evidence(fill, order, user_id, account):
    """Derived order evidence for one fill (pure). `order` is the fill's order-book row or None. placed_by equal to
    the account's user id becomes the masked account token, so the raw id never leaves the server; any other placed_by
    (a broker dealer / RMS id per the sources above) is kept as the evidence of who placed the order."""
    if order is None:
        return {'order_source':ORDER_UNKNOWN,'order_source_basis':"the fill's order is not in today's Kite order book"}
    out = {'order_tag':_clean(order.get('tag'),20),'order_variety':_clean(order.get('variety'),20),
           'order_status':_clean(order.get('status'),20),'order_status_message':_clean(order.get('status_message'),120)}
    placed_by = order.get('placed_by')
    if not placed_by or not user_id:
        return {**out,'order_source':ORDER_UNKNOWN,
                'order_source_basis':'the Kite order book row has no placed_by' if not placed_by
                else 'the account user id is not available'}
    token = masked_user(account)
    if str(placed_by) == str(user_id):
        return {**out,'placed_by':token,'user_id':token,'order_source':ORDER_YOUR,
                'order_source_basis':"placed_by equals the account's user id (Kite order book)"}
    mis = str(fill.get('product','')).upper() == 'MIS'
    return {**out,'placed_by':_clean(placed_by,20) or 'OTHER','user_id':token,
            'order_source':ORDER_BROKER_SQUARE_OFF if mis else ORDER_BROKER_PLACED,
            'order_source_basis':("placed_by differs from the account's user id on an MIS order: placed by Zerodha "
                                  "RMS/dealers, which square off MIS positions (kite.trade orders docs; Kite forum, "
                                  "Zerodha)") if mis else
                                 "placed_by differs from the account's user id: placed outside the account's own login "
                                 "(kite.trade orders docs)"}


def _gateway_read(name):
    """T-1555: one account read through the market-data gateway (MIA_KITE_GATEWAY_READS on); a rejected session raises
    the same 403 HTTPStatusError as a direct read, so the failure memory treats both alike."""
    from src.services import insight_data_client as gw
    try:
        return gw.account(name)
    except gw.GatewayReadError as error:
        if error.status == 'TOKEN_EXPIRED':
            request = httpx.Request('GET', f'{gw.base_url()}/api/account/{name}')
            raise httpx.HTTPStatusError(str(error), request=request, response=httpx.Response(403, request=request)) from error
        raise


def order_book(client, headers, cache_key=None, need=(), gateway=False, account=None):
    """{order_id: order row fields used by order_evidence} from Kite GET /orders (read-only), through the shared
    limiter ('other' family) and cached for TRADE_JOURNAL_ORDERS_CACHE_SECONDS (5) per session key. A cached book
    missing any order_id in `need` is re-read (a fill whose order arrived after the cache). ``gateway``: read through
    market-data instead (T-1555)."""
    cached = _order_books.get(cache_key) if cache_key else None
    if cached and time.monotonic()-cached[0] < _seconds('TRADE_JOURNAL_ORDERS_CACHE_SECONDS', 5) \
            and all(str(oid) in cached[1] for oid in need):
        return cached[1]
    if gateway:
        rows = _gateway_read('orders')
    else:
        _wait('other', account)
        response = client.get('https://api.kite.trade/orders', headers=headers); response.raise_for_status()
        body = response.json()
        if body.get('status') != 'success': raise ValueError('Broker rejected read')
        rows = body.get('data')
    if not isinstance(rows, list): raise ValueError('Broker rejected read')
    keep = ('placed_by','tag','variety','status','status_message')
    book = {str(row['order_id']):{k:row.get(k) for k in keep} for row in rows
            if isinstance(row, dict) and row.get('order_id')}
    if cache_key:
        _order_books.clear(); _order_books[cache_key] = (time.monotonic(), book)
    return book


def join_orders(fills, book, user_id, account):
    """Each fill plus its derived order evidence (pure). book None = the order book could not be read."""
    if book is None:
        return [{**f,'order_source':ORDER_UNKNOWN,'order_source_basis':'the Kite order book could not be read'}
                for f in fills]
    return [{**f,**order_evidence(f, book.get(str(f['order_id'])), user_id, account)} for f in fills]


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


def capture(client=None, session_date=None, account=None):
    """T-3313: ``account`` captures that registered account's fills with its own session and budget (its fills are
    stored under its own hashed user id, as every account's always were)."""
    if not _primary(account):
        account_id = kite_auth_service.known_account(account)
        key, token = kite_auth_service.credentials(account_id)
    else:
        account_id = None
        key=(kite_auth_service._read_env('ZERODHA_API_KEY') or kite_auth_service._read_env('KITE_API_KEY')).strip()
        token=(kite_auth_service._read_env('ZERODHA_ACCESS_TOKEN') or kite_auth_service._read_env('KITE_ACCESS_TOKEN')).strip()
    last, snapshots = _last_of(account_id), _snapshots_of(account_id)
    if not key or not token:
        if client is None: last.update(status='UNCONFIGURED',error_class=None)
        return {'status':'UNCONFIGURED','items':[],'pairs':[]}
    wall=_now()
    cache_key=hashlib.sha256(f'{key}:{token}:{session_date or wall.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat()}'.encode()).hexdigest()
    cached=snapshots.get(cache_key) if client is None else None
    if cached and (time.monotonic()-cached[0]<cache_seconds() or _final_snapshot(cached[2], wall)):
        return dict(cached[1])
    owned = client is None
    memory_key = (kite_auth_service.current_fingerprint() if account_id is None
                  else kite_auth_service.current_fingerprint(account_id)) + '|fills'
    if owned:
        wait = _FAILURES.retry_in(memory_key)
        if wait > 0:   # G1: a failed read is not repeated at once (logged out: not until the next login)
            return {'status':'UNAVAILABLE','error_class':_FAILURES.detail(memory_key) or 'KiteUnavailable',
                    'retry_in_seconds':None if wait == math.inf else round(wait),'items':[],'pairs':[]}
    client=client or _client()
    headers={'Authorization':f'token {key}:{token}','X-Kite-Version':'3'}
    from shared.contracts import gateway_reads
    # T-1555: profile, trades and orders through market-data (default off); market-data reads the primary account only
    gateway = owned and gateway_reads.on() and account_id is None
    try:
        if gateway:
            user_id=(_gateway_read('profile') or {}).get('user_id')
        else:
            _wait('other', account_id)
            profile=client.get('https://api.kite.trade/user/profile',headers=headers); profile.raise_for_status()
            user_id=profile.json().get('data',{}).get('user_id')
        if not user_id: raise ValueError('Missing account identity')
        account=hashlib.sha256(str(user_id).encode()).hexdigest()
        if gateway:
            trades=_gateway_read('trades')
        else:
            _wait('other', account_id)
            response=client.get('https://api.kite.trade/trades',headers=headers); response.raise_for_status()
            if response.json().get('status') != 'success': raise ValueError('Broker rejected read')
            trades=response.json()['data']
        if not isinstance(trades, list): raise ValueError('Broker rejected read')
        now=wall; today=now.astimezone(ZoneInfo('Asia/Kolkata')).date().isoformat()
        selected=session_date or today
        if selected>today: raise ValueError('Future session unavailable')
        fills=[project_fill(raw) for raw in trades]
        if fills:   # T-406: join each fill to its order; an unreadable order book leaves the source UNKNOWN
            try: book=order_book(client,headers,cache_key if owned else None,{f['order_id'] for f in fills},gateway,account_id)
            except Exception: book=None
            fills=join_orders(fills,book,user_id,account)
        with _lock:
            conn=connection()
            try:
                with conn:
                    for fill in fills:
                        session=datetime.fromisoformat(fill['at']).astimezone(ZoneInfo('Asia/Kolkata')).date().isoformat()
                        # a row stored before its order evidence was readable gains it once (T-406); otherwise unchanged
                        conn.execute('INSERT INTO broker_fills VALUES (?,?,?,?) ON CONFLICT(account,trade_id,session_date) '
                                     'DO UPDATE SET payload=excluded.payload WHERE instr(broker_fills.payload,\'"placed_by"\')=0 '
                                     'AND instr(excluded.payload,\'"placed_by"\')>0',(account,fill['trade_id'],session,json.dumps(fill)))
            finally: conn.close()
        result=_journal(account,selected,today,now.isoformat())
        report=result['report']; items=result['items']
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
        if owned:
            _FAILURES.succeeded(memory_key)
            snapshots.clear()
            snapshots[cache_key]=(time.monotonic(),dict(result),now)
            last.update(account=account,captured_at=now.isoformat(),status='AVAILABLE',error_class=None)
        return result
    except Exception as error:
        if owned:
            rejected = isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 403
            (_FAILURES.rejected if rejected else _FAILURES.failed)(memory_key, type(error).__name__)
            last.update(status='UNAVAILABLE',error_class=type(error).__name__)
        return {'status':'UNAVAILABLE','error_class':type(error).__name__,'items':[],'pairs':[]}
    finally:
        if owned: client.close()


def _journal(account, selected, today, captured_at):
    """The stored journal of one session for one account (capture and the read share it)."""
    conn=connection()
    try:
        rows=conn.execute('SELECT payload FROM broker_fills WHERE account=? AND session_date=?',(account,selected)).fetchall()
        notes=conn.execute('SELECT trade_id,payload FROM broker_trade_notes WHERE account=? AND session_date=?',(account,selected)).fetchall()
        sessions=[row[0] for row in conn.execute('SELECT DISTINCT session_date FROM broker_fills WHERE account=? ORDER BY session_date DESC LIMIT 100',(account,))]
    finally: conn.close()
    items=[json.loads(row[0]) for row in rows]; pairs=closed_pairs(items)
    report={'methodology_version':'same-day-fifo-v1','session_date':selected,'fill_count':len(items),
        'matched_portions':len(pairs),'gross_pnl':round(sum(p['gross_pnl'] for p in pairs),2),
        'reviewed_fills':len(notes),'costs_verified':False,'overnight_basis_verified':False,
        'system_comparison':'USER_RECORDED_REFERENCES_ONLY','liquid_comparison':'USER_RECORDED_OBSERVATIONS_ONLY'}
    return {'status':'AVAILABLE' if selected==today or items else 'NO_CAPTURED_HISTORY','session_date':selected,'available_sessions':sessions,
        'as_of':captured_at,'captured_at':captured_at,'items':items,'report':report,
        'coverage':'Broker current-day fills plus locally captured history; pre-capture history is unavailable',
        'pairs':pairs,'notes':{row[0]:json.loads(row[1]) for row in notes},
        'wins':sum(p['gross_pnl']>0 for p in pairs),'losses':sum(p['gross_pnl']<0 for p in pairs),
        'flat':sum(p['gross_pnl']==0 for p in pairs), 'gross_pnl':round(sum(p['gross_pnl'] for p in pairs),2),
        'limitations':['Same-day matched fills only; overnight position basis is not reconstructed.',
            'Brokerage, taxes and fees are unavailable; gross result is not net P&L.',
            'System/Liquid comparison requires explicit review notes; no causal failure diagnosis is inferred.'],
        '_account':account}


def stored(session_date=None, account=None):
    """T-1770 (review MM-04): GET /kite/trade-journal - the fills the capture stored, never a Kite call or a
    write. Until this process has captured once it is NOT_CAPTURED_YET ("no data yet", never "no fills"); after a
    failed capture the last stored fills stay, with their captured_at and the failure (last_capture). T-3313:
    ``account`` serves that registered account's own last capture."""
    account_id = None if _primary(account) else kite_auth_service.known_account(account)
    _last = _last_of(account_id)
    account=_last.get('account')
    if not account:
        if not _primary(account_id):
            _wake.set()   # T-3391: a further account not captured yet: the capture loop reads it now (no Kite call here)
        return {'status':'NOT_CAPTURED_YET' if _last.get('status') is None else _last['status'],
                'error_class':_last.get('error_class'),'captured_at':None,'items':[],'pairs':[]}
    today=_now().astimezone(ZoneInfo('Asia/Kolkata')).date().isoformat()
    selected=session_date or today
    if selected>today: return {'status':'UNAVAILABLE','error_class':'ValueError','items':[],'pairs':[]}
    result=_journal(account,selected,today,_last['captured_at'])
    result['last_capture']={'status':_last.get('status'),'error_class':_last.get('error_class')}
    return result


SALE_LOOKBACK_DAYS = 10   # calendar days of stored fills searched for a holding's last sale (a load bound)


def last_delivery_sales(lookback_days=SALE_LOOKBACK_DAYS, account=None):
    """T-2389: per symbol (upper case), the newest session in the stored fills with a delivery (CNC) SELL and the
    quantity that session sold net of its delivery buys (never below 0): {SYMBOL: {"day": date, "quantity": int}}.
    One read of broker_fills (what the capture stored); never a Kite call. T-3396: ``account`` (the stored hashed user
    id) reads that account's fills only."""
    from datetime import date, timedelta
    floor = (market_state_service.ist_today(_now()) - timedelta(days=lookback_days)).isoformat()
    conn = connection()
    try:
        rows = conn.execute('SELECT session_date, payload FROM broker_fills WHERE session_date >= ? '
                            + ('AND account = ? ' if account else '') + 'ORDER BY session_date DESC',
                            (floor, account) if account else (floor,)).fetchall()
    finally:
        conn.close()
    days, net = {}, {}
    for session_date, payload in rows:
        fill = json.loads(payload)
        if str(fill.get('product') or '').upper() != 'CNC' or fill.get('side') not in ('BUY', 'SELL'):
            continue
        symbol = str(fill.get('symbol') or '').upper()
        if fill['side'] == 'SELL':
            days.setdefault(symbol, session_date)   # newest first: the first SELL seen is the last sale's session
        key = (symbol, session_date)
        net[key] = net.get(key, 0) + (1 if fill['side'] == 'SELL' else -1) * int(fill.get('quantity') or 0)
    return {symbol: {'day': date.fromisoformat(day), 'quantity': max(0, net.get((symbol, day), 0))}
            for symbol, day in days.items()}


def save_note(trade_id, note, session_date=None):
    state=stored(session_date=session_date); account=state.get('_account')
    if not account or trade_id not in {row['trade_id'] for row in state['items']}:
        raise ValueError('Fill unavailable in current account session')
    conn=connection()
    try:
        with conn: conn.execute('INSERT OR REPLACE INTO broker_trade_notes VALUES (?,?,?,?)',(account,trade_id,state['session_date'],json.dumps({**note,'reviewed_at':datetime.now(timezone.utc).isoformat()})))
        _snapshots.clear()
    finally: conn.close()


def plan(now, final_done):
    """G1 (time-awareness audit #3): when the background fill capture runs. Returns (run_now, wait_seconds).

    Fills can only appear while prices can move, so the capture runs every SESSION_CAPTURE_SECONDS from the pre-open
    until the session's bars are final (shared.session.bars_final_at: the F&O close plus the settle), then ONE final
    run per quiet spell (``final_done`` = the bars_final_at value already captured, so a weekend or a restart reads
    Kite once), then sleeps until the next session open (shared.session.session_open_at of today or next_session),
    waking at most every RECHECK_SECONDS only to re-read the calendar (no Kite call). A day the calendar cannot verify
    (UNKNOWN / SPECIAL_PENDING, or a quiet spell it cannot place) runs every UNVERIFIED_CAPTURE_SECONDS."""
    from src.services import market_state_service as ms
    mod, sched = ms._schedule_module(), ms._schedule()
    day = now.astimezone(mod.IST).date()
    state = sched.day_state(day)
    if state not in ('OPEN', 'WEEKEND', 'HOLIDAY'):
        return True, UNVERIFIED_CAPTURE_SECONDS
    final = market_state_service.settled_since(now)
    if final is None:
        era = sched.era_for(day)
        starts = sched.at(day, mod.session_span(era.segments)[0]) if state == 'OPEN' and era else None
        if starts is not None and now >= starts:
            return True, SESSION_CAPTURE_SECONDS   # pre-open, session or the settle after the F&O close
        return True, UNVERIFIED_CAPTURE_SECONDS    # the calendar cannot place this quiet spell (fail closed: slow)
    if final_done != final:
        return True, 0.0
    opens = mod.session_open_at(day, schedule=sched) if state == 'OPEN' else None
    if opens is None or opens <= now:
        opens = mod.session_open_at(mod.next_session(day, schedule=sched), schedule=sched)
    if opens is None:
        return False, UNVERIFIED_CAPTURE_SECONDS
    return False, max(1.0, min(RECHECK_SECONDS, (opens - now).total_seconds()))


def _final_snapshot(taken_at, now):
    """A snapshot read after this quiet spell's bars became final still holds every fill Kite has (G1), unless Kite's
    positions changed since (mark_changed: the evidence beats the calendar, the next read goes to Kite)."""
    if time.monotonic() < _changed_until:
        return False
    final = market_state_service.settled_since(now)
    return final is not None and taken_at is not None and taken_at >= final


def run_once(final_done):
    """One loop step: capture when ``plan`` says so; returns (wait_seconds, final_done). The final run of a quiet
    spell counts as done only when Kite answered (a failed or not-logged-in one is retried every
    UNVERIFIED_CAPTURE_SECONDS; the failure memory keeps that from calling Kite until a new login)."""
    now = _now()
    run, wait = plan(now, final_done)
    changed = time.monotonic() < _changed_until   # T-1770: a fill just happened (mark_changed)
    if run or changed:
        result = capture()
    for account in kite_auth_service.other_accounts():   # T-3313: each further account's own book (no-op with one)
        # T-3391: a further account without a good capture in this process (logged in after the quiet spell's final
        # run, a broker restart, a new login after a failure) is captured on the next step, not at the next session
        # open: until then its stored journal had no fills and the Tracker dropped that whole account (no legs, no
        # trades). capture()'s failure memory keeps a logged-out account from calling Kite until its next login.
        if (run or changed or _last_of(account).get('status') != 'AVAILABLE')                 and all(kite_auth_service.credentials(account)):
            capture(account=account)
    if run or changed:
        if run and wait == 0.0:
            if result.get('status') in ('AVAILABLE', 'NO_CAPTURED_HISTORY'):
                final_done = market_state_service.settled_since(now)
                wait = plan(now, final_done)[1]
            else:
                wait = UNVERIFIED_CAPTURE_SECONDS
    if changed:   # capture at the short cadence for the change window, so the Tracker's stored read carries the fill
        wait = min(wait, cache_seconds())
    return wait, final_done


def start():
    global _worker
    if _worker and _worker.is_alive(): return
    _stop.clear()
    def loop():
        final_done = None
        while not _stop.is_set():
            wait, final_done = run_once(final_done)
            _wake.wait(wait)
            _wake.clear()
    _worker=threading.Thread(target=loop,daemon=True,name='broker-fill-capture'); _worker.start()


def stop():
    _stop.set(); _wake.set()
